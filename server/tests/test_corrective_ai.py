import json
from dataclasses import replace
from io import BytesIO
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select

from server.foundation.assistant_models import DocumentChunk
from server.foundation.document_ai import DocumentAnalysis, merge_analysis
from server.foundation.extraction import Extraction, Page
from server.foundation.generation import Explanation
from server.foundation.groq import Groq
from server.foundation.gemini import Gemini, provider_schema
from server.foundation.answering import SelectionError
from server.foundation.auth import deliver_code
from server.foundation.models import DocumentPage
from server.foundation.storage import SupabaseStorage
from server.tests.test_assistant import ask, conversation, seed_document
from server.tests.test_foundation import FIRST_EMAIL, SECOND_EMAIL, client, database, signup


@pytest.fixture(autouse=True)
def isolate_answer_validation_from_routing(monkeypatch):
    # These pre-existing tests isolate the answer validator, not the new planner.
    from server.foundation.answering import ModelUnavailable
    def unavailable(*args, **kwargs):
        raise ModelUnavailable("Planner disabled for isolated answer tests")
    monkeypatch.setattr("server.foundation.routing.plan", unavailable)


def test_gemini_schema_simplification_keeps_local_validation(monkeypatch):
    monkeypatch.setenv('AI_TEST_BUDGET_USD','1')
    monkeypatch.setattr('server.foundation.ai_budget.reserve',lambda *args:None)
    schema = provider_schema(DocumentAnalysis.model_json_schema())
    assert schema['required'] == DocumentAnalysis.model_json_schema()['required']
    assert 'maxItems' not in json.dumps(schema)
    assert 'maxLength' not in json.dumps(schema)
    assert schema['properties']['kind']['enum']

    class MockTransport:
        def open(self, request, timeout):
            if request.full_url.endswith(':countTokens'): return BytesIO(b'{"totalTokens":10}')
            assert json.loads(request.data)['generationConfig']['responseJsonSchema'] == provider_schema(Explanation.model_json_schema())
            invalid = {'paragraphs': [{'text': 'x' * 801, 'sources': [1]}]}
            return BytesIO(json.dumps({'candidates': [{'finishReason': 'STOP', 'content': {
                'parts': [{'text': json.dumps(invalid)}]}}]}).encode())

    provider = Gemini('synthetic-key', 'gemini-3.1-flash-lite')
    provider.http = MockTransport()
    with pytest.raises(SelectionError, match='Invalid Gemini response'):
        provider.generate('Synthetic instruction', [{'text': 'Synthetic content'}], Explanation)


def test_generated_history_stops_showing_corrected_or_deleted_evidence(client):
    api, codes = client
    owner = signup(api, codes, FIRST_EMAIL)
    visitor = signup(api, codes, SECOND_EMAIL)
    chat = conversation(api, owner)
    document = seed_document(api, FIRST_EMAIL)
    requests = []

    class MockGemini:
        def generate(self, system, parts, schema):
            record = json.loads(parts[0]["text"])
            requests.append(record)
            assert schema is Explanation
            assert any(item["kind"] == "knowledge" for item in record["sources"])
            lab = next(item for item in record["sources"] if item["kind"] == "lab")
            return Explanation.model_validate({"paragraphs": [{
                "text": "The report records the demo analyte as 01.20 mg/dL.", "sources": [lab["id"]],
            }]})

    api.app.state.settings = replace(api.app.state.settings, ai_provider="gemini")
    api.app.state.explainer = MockGemini()
    question = "Explain my demo analyte and what a CBC measures."
    answer = ask(api, chat, owner, question, document_id=document)
    assert answer["answer_mode"] == "generated" and len(answer["citations"]) == 1
    assert ask(api, chat, owner, question, document_id=document)["answer_mode"] == "generated"
    assert requests[-1]["recent_questions"] == [question]
    assert api.get(f"{chat}/messages", headers=visitor).status_code == 404
    source_id = answer["citations"][0]["source_id"]
    correction = {"version": 1, "name": "Demo analyte", "value": "5.50", "unit": "mg/dL", "reference": "1 - 2"}
    assert api.patch(f"/documents/{document}/results/{source_id}", headers=owner, json=correction).status_code == 200
    history = api.get(f"{chat}/messages", headers=owner).json()
    assert history[-1]["status"] == "source_removed"
    assert history[-1]["citations"] == []
    assert api.get("/overview", headers=owner).json()["above"] == 1
    assert api.get("/overview", headers=visitor).json()["above"] == 0
    assert api.delete(f"/documents/{document}", headers=owner).status_code == 204
    assert api.get("/overview", headers=owner).json()["results"] == 0


@pytest.mark.parametrize("source, text", [(40, "A CBC measures blood cells."), (1, "A CBC counts 147 things.")])
def test_invalid_generated_citations_or_numbers_are_not_displayed(client, source, text):
    api, codes = client
    owner = signup(api, codes, FIRST_EMAIL)
    chat = conversation(api, owner)

    class MockGemini:
        def generate(self, *_):
            return Explanation.model_validate({"paragraphs": [{"text": text, "sources": [source]}]})

    api.app.state.settings = replace(api.app.state.settings, ai_provider="gemini")
    api.app.state.explainer = MockGemini()
    answer = ask(api, chat, owner, "What is a complete blood count?", scope="general")
    assert answer["status"] == "invalid_evidence" and answer["citations"] == []
    api.app.state.explainer = None
    assert ask(api, chat, owner, "What is a complete blood count?", scope="general")["status"] == "ai_unavailable"


def test_trained_index_path_accepts_semantic_hits_without_literal_overlap(client):
    api, codes = client
    owner = signup(api, codes, FIRST_EMAIL)
    other = signup(api, codes, SECOND_EMAIL)
    document = seed_document(api, FIRST_EMAIL)
    vector = [1.0] + [0.0] * 383
    with api.app.state.sessions.begin() as db:
        chunk = db.scalar(select(DocumentChunk).join(DocumentPage).where(DocumentPage.document_id == UUID(document)))
        chunk.semantic_embedding = json.dumps(vector)
        chunk.semantic_model = "fake-model@a"

    class MockEmbedder:
        model_id = "fake-model@a"

        def vectors(self, _):
            return [vector]

    api.app.state.embedder = MockEmbedder()
    answer = ask(api, conversation(api, owner), owner, "My unrelated paraphrase", scope="records")
    assert answer["citations"][0]["document_id"] == document
    assert ask(api, conversation(api, other), other, "My unrelated paraphrase", scope="records")["citations"] == []
    api.app.state.embedder.model_id = "fake-model@b"
    assert ask(api, conversation(api, owner), owner, "My unrelated paraphrase", scope="records")["citations"] == []


def test_selected_report_overview_does_not_require_matching_search_terms(client):
    api, codes = client
    owner = signup(api, codes, FIRST_EMAIL)
    document = seed_document(api, FIRST_EMAIL, "Demonstration marker cedar was observed.")
    api.app.state.settings = replace(api.app.state.settings, ai_provider="groq")

    class MockGroq:
        def generate(self, system, parts, schema):
            source, = json.loads(parts[0]["text"])["sources"]
            assert source["kind"] == "document"
            return schema.model_validate({"paragraphs": [{"text": source["text"], "sources": [source["id"]]}]})

    api.app.state.explainer = MockGroq()
    chat = conversation(api, owner)
    for question in ("What does the report say?", "How is my condition according to report?"):
        answer = ask(api, chat, owner, question, document_id=document)
        assert answer["answer_mode"] == "generated"
        assert answer["citations"][0]["document_id"] == document


def test_multimodal_schema_preserves_uncertainty_and_raw_film_boundary():
    base = Extraction("unknown", None, [Page(1, "Synthetic OCR source", "ocr", True)], [], True)
    payload = {"kind": "lab_report", "labs": [{
        "page": 1, "label": "Marker", "value": "2.5", "unit": "mg/L", "reference": "1 - 2",
        "quote": "Marker 2.5 mg/L 1 - 2", "uncertain": False, "reported_flag": None,
    }], "findings": [], "report_date": None, "summary": "The marker is 2.5 mg/L."}
    extraction = merge_analysis(base, DocumentAnalysis.model_validate(payload), {1: base.pages[0]}, True)
    assert extraction.results[0][2]["value"] == "2.5"
    assert extraction.results[0][3] is False
    assert extraction.analysis["status"] == "analyzed" and extraction.analysis["summary"] is not None
    payload["kind"] = "imaging_film"
    film = merge_analysis(base, DocumentAnalysis.model_validate(payload), {1: base.pages[0]}, True)
    assert film.analysis["status"] == "written_report_required"
    assert film.results == [] and film.analysis["summary"] is None


def test_groq_adapter_uses_inline_images_and_validates_response():
    provider = Groq("test-token", "qwen/qwen3.8-27b")
    reply = json.dumps({"choices": [{"finish_reason": "stop", "message": {"content": '{"paragraphs":[]}'}}]})

    class MockTransport:
        def open(self, request, timeout):
            payload = json.loads(request.data)
            assert request.full_url == "https://api.groq.com/openai/v1/chat/completions"
            assert request.get_header("Authorization") == "Bearer test-token"
            assert request.get_header("User-agent") == "VitaAI-Integration/2.0"
            assert payload["response_format"] == {"type": "json_object"}
            assert payload["messages"][1]["content"][1]["image_url"]["url"] == "data:image/png;base64,ZmFrZQ=="
            return BytesIO(reply.encode())

    provider.http = MockTransport()
    result = provider.generate("Synthetic model test", [
        {"text": "Synthetic document"}, {"inlineData": {"mimeType": "image/png", "data": "ZmFrZQ=="}},
    ], Explanation)
    assert result.paragraphs == []


def test_brevo_adapter_sends_only_verification_payload(client, monkeypatch):
    api, _ = client
    settings = replace(api.app.state.settings, email_provider="brevo", brevo_api_key="stub",
                       brevo_from_email="synthetic-sender@example.com")
    calls = []

    class MockTransport:
        def open(self, request, timeout):
            calls.append(request)
            return BytesIO()

    monkeypatch.setattr("server.foundation.auth.build_opener", lambda *_: MockTransport())
    deliver_code(settings, "synthetic-recipient@example.com", "123456")
    request, = calls
    assert request.full_url == "https://api.brevo.com/v3/smtp/email"
    body = json.loads(request.data)
    assert set(body) == {"sender", "to", "subject", "textContent"}
    assert "123456" in body["textContent"]
    deliver_code(replace(settings, brevo_sandbox=True), "synthetic-recipient@example.com", "123456")
    assert json.loads(calls[-1].data)["headers"] == {"X-Sib-Sandbox": "drop"}


def test_supabase_storage_requires_private_bucket_and_uses_authenticated_objects(monkeypatch):
    document = uuid4()
    calls = []

    class MockTransport:
        def open(self, request, timeout):
            calls.append(request)
            if request.full_url.endswith("bucket/originals"):
                return BytesIO(b'{"public": false}')
            if request.full_url.endswith("bucket/public-originals"):
                return BytesIO(b'{"public": true}')
            if request.get_method() == "GET":
                return BytesIO(b"synthetic original")
            return BytesIO(b"[]")

    monkeypatch.setattr("server.foundation.storage.build_opener", lambda *_: MockTransport())
    url = "https://example.supabase.co"
    with pytest.raises(ValueError, match="private Supabase bucket"):
        SupabaseStorage(url, "public-originals", "sb_secret_test")
    storage = SupabaseStorage(url, "originals", "sb_secret_test")
    storage.save(document, BytesIO(b"synthetic original"))
    assert calls[-1].get_header("X-upsert") == "false"
    assert calls[-1].get_header("Apikey") == "sb_secret_test"
    with storage.materialize(document) as path:
        assert path.read_bytes() == b"synthetic original"
        assert calls[-1].full_url.endswith(f"object/authenticated/originals/{document.hex}")
    assert not path.exists()
    storage.delete(document)
    assert calls[-1].get_method() == "DELETE"
    assert json.loads(calls[-1].data) == {"prefixes": [document.hex]}
