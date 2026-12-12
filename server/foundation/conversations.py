import re
from time import time
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from .answering import (
    MESSAGES, PROMPT_VERSION, ModelUnavailable, SelectionError, guardrail, redact_unsafe_passages, rerank,
)
from .assistant_models import AnswerCitation, Conversation, ConversationMessage
from .dependencies import CurrentAccount, Database
from . import generation, routing
from .answering import AIBudgetExceeded
from .records import owned_documents
from .models import Document
from .retrieval import REPORT_OVERVIEW, Evidence, find_lab_values, resolve_evidence, resolve_evidence_batch, retrieve_general, retrieve_private


router = APIRouter(prefix="/conversations", tags=["assistant"])
FOLLOW_UP = re.compile(
    r"\b(?:it|its|that|those|these|the same|from before|and the|what about the)\b"
    r"|^(?:what|which) (?:was|is|were|are) (?:the )?(?:value|result|unit|range)\b", re.I,
)
PERSONAL = re.compile(r"\b(?:my|mine|myself|in (?:this|the) report|from (?:this|the) report)\b", re.I)
NUMERIC = re.compile(
    r"\b(?:value|result|level|unit|reference range|how (?:much|high|low)|number)s?\b", re.I,
)
IMAGING = re.compile(r"\b(?:x[\s-]?rays?|mri|ct scan|radiolog\w*|brain)\b", re.I)
SUMMARY = re.compile(r"^(?:please )?(?:summari[sz]e|show)(?:\b|$)", re.I)
GREETING = re.compile(r"(?:hi|hey|hello)(?:[ ,]+how are you)?[!?.]*$", re.I)
INVENTORY = re.compile(r"(?:what|which|list|show).{0,30}(?:reports|records|documents).{0,24}(?:uploaded|have|here)|(?:list|show) my (?:reports|records|documents)", re.I)
ANSWER_CAP = 2


class Question(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    question: str = Field(min_length=1, max_length=1200)
    scope: Literal["auto", "general", "records"] = "auto"
    document_id: UUID | None = None


def require_conversation(db: Session, account_id: UUID, conversation_id: UUID, *, lock=False):
    statement = select(Conversation).where(
        Conversation.id == conversation_id, Conversation.account_id == account_id
    )
    if lock:
        statement = statement.with_for_update()
    conversation = db.scalar(statement)
    if conversation is None:
        raise HTTPException(404, "Conversation not found")
    return conversation


def last_subject(db: Session, conversation_id: UUID):
    return db.scalar(
        select(ConversationMessage).where(
            ConversationMessage.conversation_id == conversation_id,
            ConversationMessage.role == "user", ConversationMessage.subject.is_not(None),
        ).order_by(ConversationMessage.sequence.desc()).limit(1)
    )


def context(db: Session, account_id: UUID, conversation_id: UUID, payload: Question):
    if payload.scope == "general" and payload.document_id:
        raise HTTPException(422, "A general question cannot select a private report")
    prior = last_subject(db, conversation_id) if FOLLOW_UP.search(payload.question) else None
    inherited = prior is not None and (
        payload.scope == "auto" or payload.scope == prior.scope
    ) and (payload.document_id is None or payload.document_id == prior.document_context)
    document_id = payload.document_id or (prior.document_context if inherited else None)
    if (document_id is None and payload.scope != "general"
            and re.search(r"\b(?:latest|most recent)\b.{0,40}\b(?:report|record)\b", payload.question, re.I)):
        recent = owned_documents(account_id).where(Document.status.in_(("ready", "needs_review")))
        if re.search(r"\b(?:laboratory|lab|blood|cbc)\b", payload.question, re.I):
            recent = recent.where(Document.kind == "lab_report")
        elif IMAGING.search(payload.question):
            recent = recent.where(Document.kind == "radiology_report")
        document_id = db.scalar(recent.with_only_columns(Document.id)
                                .order_by(Document.uploaded_at.desc().nulls_last(), Document.id).limit(1))
    if document_id or (PERSONAL.search(payload.question) and payload.scope == "auto"):
        scope = "records"
    elif payload.scope != "auto":
        scope = payload.scope
    else:
        scope = prior.scope if inherited else "general"
    subject = prior.subject if inherited else payload.question
    query = f"{subject}\n{payload.question}"[:1800] if inherited else payload.question
    if document_id is not None:
        document = db.scalar(owned_documents(account_id).where(Document.id == document_id))
        if document is None:
            if payload.document_id:
                raise HTTPException(404, "Document not found")
            return scope, document_id, subject, query, "source_removed"
        if document.status in ("queued", "processing"):
            return scope, document_id, subject, query, "report_processing"
        if document.status == "failed":
            return scope, document_id, subject, query, "report_failed"
        if document.kind == "imaging_film":
            return scope, document_id, subject, query, "imaging_no_report"
    return scope, document_id, subject, query, None


def choose_evidence(
    request: Request, db: Session, account_id: UUID, payload: Question,
    scope: str, document_id: UUID | None, query: str,
) -> tuple[str, list[Evidence]]:
    generating = request.app.state.settings.ai_provider in ("gemini", "groq")
    options = {"model_id": "lexical-only"} if generating else {}
    embedder = request.app.state.embedder
    if embedder:
        try:
            options = {"semantic": embedder.vectors([query])[0], "model_id": embedder.model_id}
        except SelectionError:
            options = {"model_id": embedder.model_id}
    report_overview = document_id is not None and REPORT_OVERVIEW.fullmatch(payload.question)
    if report_overview:
        candidates = retrieve_private(db, account_id, payload.question, document_id)
    elif scope == "records":
        labs = redact_unsafe_passages(find_lab_values(db, account_id, query, document_id))
        if len(labs) > 1:
            return "ambiguous", []
        if len(labs) == 1 and not generating:
            return "evidence", labs
        if not generating and NUMERIC.search(payload.question):
            return "insufficient", []
        candidates = labs + retrieve_private(db, account_id, query, document_id, **options)
        if generating and payload.scope == "auto" and candidates:
            candidates = candidates[:4] + retrieve_general(db, query, **options)[:2]
    else:
        candidates = retrieve_general(db, query, **options)
    candidates = redact_unsafe_passages(candidates)
    if not candidates:
        if scope == "records" and IMAGING.search(payload.question):
            return "imaging_no_report", []
        if document_id is not None:
            return "report_no_match", []
        return "insufficient", []
    settings = request.app.state.settings
    if generating:
        return "evidence", candidates[:6]
    model = request.app.state.assistant_model
    if settings.rag_embedding_model and len(candidates) > 1:
        try:
            candidates = rerank(model, settings.rag_embedding_model, query, candidates)
        except SelectionError:
            # The default retrieval order is available independently of the optional reranker.
            pass
    if settings.rag_answer_model:
        try:
            candidates = model.select(settings.rag_answer_model, query, candidates)
        except ModelUnavailable:
            return "model_unavailable", []
        except SelectionError:
            return "invalid_evidence", []
    else:
        candidates = candidates[:ANSWER_CAP if report_overview or SUMMARY.search(payload.question) else 1]
    return ("evidence", candidates) if candidates else ("insufficient", [])


def source_link(message_id: UUID, evidence: Evidence, position: int) -> AnswerCitation:
    keys = {"document": "document_chunk_id", "knowledge": "knowledge_passage_id", "lab": "lab_result_id"}
    return AnswerCitation(message_id=message_id, position=position, **{keys[evidence.kind]: evidence.id})


def citation_source(citation: AnswerCitation):
    if citation.document_chunk_id:
        return citation.document_chunk_id, "document"
    if citation.knowledge_passage_id:
        return citation.knowledge_passage_id, "knowledge"
    return citation.lab_result_id, "lab"


def answer_text(kind: str, evidence: list[Evidence]) -> str:
    if kind != "evidence":
        return MESSAGES[kind]
    if len(evidence) == 1 and evidence[0].lab is not None:
        entry = evidence[0]
        lab = entry.lab
        amount = f"{lab['value']} {lab['unit']}" if lab["unit"] else lab["value"]
        if entry.uncertain:
            return f"The extracted text appears to list {lab['name']} as {amount}. OCR can misread characters. You can compare it with the cited page."
        label = "Your correction lists" if entry.corrected else "Your report lists"
        return f"{label} {lab['name']} as {amount}."
    return "\n\n".join(
        f"Uncertain extracted text:\n{entry.text}" if entry.uncertain else entry.text for entry in evidence
    )


def response_message(message: ConversationMessage, kind=None, evidence=()):
    response = {
        "id": message.id, "sequence": message.sequence, "role": message.role,
        "scope": message.scope, "document_id": message.document_context,
    }
    if message.role == "user":
        return {**response, "question": message.question}
    evidence = list(evidence)
    generated = kind in ("generated", "social")
    if generated:
        saved = message.generated_reply
        if not saved or message.source_digest != generation.fingerprint(evidence):
            kind, evidence, generated = "source_removed", [], False
        else:
            evidence = [evidence[index - 1] for index in saved["positions"]]
    status = "needs_review" if kind == "evidence" and any(item.uncertain for item in evidence) else kind
    return {
        **response, "status": status,
        "answer": message.generated_reply["text"] if generated else answer_text(kind, evidence),
        "answer_mode": "generated" if generated else "extractive" if kind == "evidence" else None,
        "model": message.generated_reply.get("model") if generated else None,
        "prompt_version": message.prompt_version,
        "trends": (message.generated_reply or {}).get("trends", []) if generated else [],
        "activity": (message.generated_reply or {}).get("activity", []) if generated else [],
        "general_knowledge": (message.generated_reply or {}).get("general_knowledge", False) if generated else False,
        "citations": [
            {
                "source_id": item.id, "kind": item.kind, "title": item.title, "excerpt": item.text,
                "document_id": item.document_id, "page": item.page, "uncertain": item.uncertain,
                "url": item.url, "publisher": item.publisher, "version": item.version,
                "lab": item.lab, "corrected": item.corrected,
            }
            for item in evidence
        ],
    }


def include_inventory(db: Session, account_id: UUID, reply: dict) -> dict:
    if reply.get("status") == "report_inventory":
        records = db.scalars(owned_documents(account_id).order_by(
            Document.uploaded_at.desc().nulls_last(), Document.id,
        ).limit(6)).all()
        reply["reports"] = [{"id": record.id, "filename": record.filename} for record in records]
        if not records:
            reply["answer"] = "You haven’t uploaded any reports yet."
    return reply


@router.post("", status_code=201)
def create_conversation(db: Database, account: CurrentAccount):
    record = Conversation(account_id=account.id, created_at=int(time()))
    db.add(record)
    db.commit()
    return {"id": record.id, "created_at": record.created_at}


@router.get("")
def conversations(
    db: Database, account: CurrentAccount, offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
):
    first_question = (select(ConversationMessage.question).where(
        ConversationMessage.conversation_id == Conversation.id, ConversationMessage.role == "user",
    ).order_by(ConversationMessage.sequence).limit(1).scalar_subquery())
    records = db.execute(
        select(Conversation, first_question).where(Conversation.account_id == account.id)
        .order_by(Conversation.created_at.desc(), Conversation.id).offset(offset).limit(limit)
    )
    return [{"id": item.id, "created_at": item.created_at,
             "title": " ".join((question or "").split()[:8])[:64]}
            for item, question in records]


@router.delete("/{conversation_id}", status_code=204)
def delete_conversation(conversation_id: UUID, db: Database, account: CurrentAccount):
    record = require_conversation(db, account.id, conversation_id, lock=True)
    db.delete(record)
    db.commit()
    return Response(status_code=204)


@router.get("/{conversation_id}/messages")
def messages(
    conversation_id: UUID, db: Database, account: CurrentAccount,
    before: Annotated[int | None, Query(ge=1)] = None,
    limit: Annotated[int, Query(ge=1, le=40)] = 20,
):
    require_conversation(db, account.id, conversation_id)
    statement = select(ConversationMessage).where(ConversationMessage.conversation_id == conversation_id)
    if before is not None:
        statement = statement.where(ConversationMessage.sequence < before)
    history = db.scalars(statement.order_by(ConversationMessage.sequence.desc()).limit(limit)).all()
    references=db.scalars(select(AnswerCitation).where(AnswerCitation.message_id.in_([m.id for m in history])).order_by(AnswerCitation.position)).all()
    resolved=resolve_evidence_batch(db,account.id,[citation_source(ref) for ref in references])
    linked={}
    for ref,item in zip(references,resolved):
        if item:linked.setdefault(ref.message_id,[]).append(item)
    response = []
    for message in reversed(history):
        if message.role == "user" or message.answer_kind not in ("evidence", "generated", "social"):
            response.append(include_inventory(db, account.id, response_message(message, message.answer_kind)))
            continue
        evidence = redact_unsafe_passages(linked.get(message.id,[]))
        response.append(response_message(message, message.answer_kind if evidence or message.answer_kind == "social" else "source_removed", evidence))
    return response


@router.post("/{conversation_id}/messages", status_code=201, max_body_size=16 * 1024)
def add_message(
    conversation_id: UUID, payload: Question, request: Request, db: Database, account: CurrentAccount
):
    if getattr(request.state, 'demo', False):
        from .auth import rate_limit
        rate_limit(request, 'demo-chat', db.info['demo_session_digest'], 3)
    conversation = require_conversation(db, account.id, conversation_id, lock=True)
    if request.app.state.settings.agent_enabled:
        return agent_exchange(conversation, conversation_id, payload, request, db, account)
    scope, document_id, subject, query, missing = context(db, account.id, conversation_id, payload)
    provider = request.app.state.settings.ai_provider
    generating = provider in ("gemini", "groq")
    guarded = guardrail(payload.question, explain_reports=generating)
    generated_reply = source_digest = None
    routed = None
    routed_ids = []
    if generating and not guarded:
        try:
            routed, routed_ids = routing.plan(request.app.state.explainer, db, account.id,
                                              conversation_id, payload.question, payload.document_id)
            scope = routed.intent if routed.intent != "social" else "general"
            query = routed.query
            if scope == "general":
                document_id, missing = None, None
            elif routed_ids:
                document_id, missing = None, None
        except (ModelUnavailable, SelectionError):
            pass
    if guarded or missing:
        kind, evidence = guarded or missing, []
        subject = None
    elif (routed and routed.intent == "social") or GREETING.fullmatch(payload.question) or (payload.scope != "general" and INVENTORY.search(payload.question)):
        kind, evidence, subject = "greeting" if (routed and routed.intent == "social") or GREETING.fullmatch(payload.question) else "report_inventory", [], None
        if generating and kind == "greeting":
            try:
                result = generation.greet(request.app.state.explainer, payload.question)
                generated_reply = result
                source_digest = generation.fingerprint([])
                kind = "social"
            except ModelUnavailable:
                kind = "ai_unavailable"
            except SelectionError:
                kind = "invalid_evidence"

    else:
        if routed and scope == "records" and routed_ids:
            from .retrieval import private_labs, lab_evidence
            selected = []
            for identifier in routed_ids:
                if routed.overview:
                    selected.extend(retrieve_private(db, account.id, "summarize report", identifier)[:1])
                    selected.extend(lab_evidence(*row) for row in db.execute(private_labs(account.id, identifier)).all()[:12])
                else:
                    selected.extend(retrieve_private(db, account.id, query, identifier)[:2])
            selected = redact_unsafe_passages(selected)[:40]
            selected += retrieve_general(db, query)[:2]
            kind = "evidence" if selected else "insufficient"
        elif routed and scope == "records" and not routed_ids:
            kind, selected = "insufficient", []
        else:
            kind, selected = choose_evidence(request, db, account.id, payload, scope, document_id, query)
        if generating and kind == "evidence":
            explainer = request.app.state.explainer
            try:
                if explainer is None:
                    raise ModelUnavailable("No hosted generator is enabled")
                history = db.scalars(select(ConversationMessage.question).where(
                    ConversationMessage.conversation_id == conversation_id, ConversationMessage.role == "user",
                    ConversationMessage.scope == scope, ConversationMessage.document_context == document_id,
                ).order_by(ConversationMessage.sequence.desc()).limit(3)).all()
                result = generation.explain(explainer, payload.question, list(reversed(history)), selected)
                if result["positions"]:
                    result["model"] = getattr(explainer, "model", None)
                    generated_reply, source_digest = result, generation.fingerprint(selected)
                    kind = "generated"
                else:
                    kind, selected = "insufficient", []
            except ModelUnavailable:
                kind, selected = "ai_unavailable", []
            except SelectionError:
                kind, selected = "invalid_evidence", []
        resolved = {}
        # Revalidate ownership after inference and lock multiple documents in a consistent order.
        for original in sorted(selected, key=lambda item: (str(item.document_id), str(item.id))):
            resolved[original.id] = resolve_evidence(
                db, account.id, original.id, original.kind, lock=True,
            )
        evidence = redact_unsafe_passages([
            resolved[item.id] for item in selected if resolved[item.id] is not None
        ])
        if selected and len(evidence) != len(selected):
            kind, evidence = "source_removed", []
        if kind == "generated" and source_digest != generation.fingerprint(evidence):
            kind, evidence = "source_removed", []
        if kind != "generated":
            generated_reply = source_digest = None
    if evidence and scope == "records" and document_id is None:
        source_documents = {item.document_id for item in evidence if item.document_id}
        if len(source_documents) == 1:
            document_id = next(iter(source_documents))
    sequence = conversation.next_sequence
    conversation.next_sequence += 2
    user_message = ConversationMessage(
        conversation_id=conversation.id, sequence=sequence, role="user", question=payload.question,
        scope=scope, document_context=document_id, subject=subject,
    )
    answer = ConversationMessage(
        conversation_id=conversation.id, sequence=sequence + 1, role="assistant", answer_kind=kind,
        scope=scope, document_context=document_id,
        prompt_version=f"{provider}:{generation.PROMPT_VERSION}" if generating else PROMPT_VERSION,
        generated_reply=generated_reply, source_digest=source_digest,
    )
    db.add_all([user_message, answer])
    db.flush()
    db.add_all([source_link(answer.id, item, rank) for rank, item in enumerate(evidence, 1)])
    response = {"user": response_message(user_message),
                "assistant": include_inventory(db, account.id, response_message(answer, kind, evidence))}
    db.commit()
    return response



def agent_exchange(conversation, conversation_id, payload, request, db, account):
    from .health_agent import run
    import logging
    if payload.document_id:
        document=db.scalar(owned_documents(account.id).where(Document.id==payload.document_id))
        if document is None: raise HTTPException(404,"Report not found")
    account_id=account.id
    starting_sequence=conversation.next_sequence
    # Inference may take minutes on a CPU. Do not keep a connection/row lock idle.
    db.commit()
    guarded=guardrail(payload.question,explain_reports=True)
    if guarded not in ('urgent','unsafe_request'): guarded=None
    evidence=[];result=None
    if guarded:
        kind=guarded
    else:
        try:
            if GREETING.fullmatch(payload.question.strip()):
                result=generation.greet(request.app.state.explainer,payload.question)
            else:
                result,evidence=run(request.app.state.explainer,request.app.state.embedder,db,
                    account_id,conversation_id,payload.question,payload.document_id,payload.scope=='general')
            kind='generated' if evidence else 'social'
        except AIBudgetExceeded:
            kind='ai_budget_exhausted'
        except ModelUnavailable:
            kind='local_ai_unavailable' if request.app.state.settings.ai_provider=='ollama' else 'ai_unavailable'
        except SelectionError as error:
            logging.getLogger(__name__).warning('Agent validation failed: %s',str(error))
            kind='invalid_evidence'
    scope='general' if payload.scope=='general' or not any(e.document_id for e in evidence) else 'records'
    conversation=require_conversation(db,account_id,conversation_id,lock=True)
    if conversation.next_sequence!=starting_sequence:
        raise HTTPException(409,'Conversation changed while answering. Please send your question again.')
    sequence=conversation.next_sequence;conversation.next_sequence+=2
    user=ConversationMessage(conversation_id=conversation_id,sequence=sequence,role='user',
        question=payload.question,scope=scope,document_context=payload.document_id,subject=payload.question)
    answer=ConversationMessage(conversation_id=conversation_id,sequence=sequence+1,role='assistant',
        answer_kind=kind,scope=scope,document_context=payload.document_id,prompt_version='langgraph-health-v1',
        generated_reply=result,source_digest=generation.fingerprint(evidence) if result else None)
    db.add_all([user,answer]);db.flush()
    db.add_all([source_link(answer.id,e,i) for i,e in enumerate(evidence,1)])
    response={'user':response_message(user),'assistant':response_message(answer,kind,evidence)}
    db.commit()
    return response
