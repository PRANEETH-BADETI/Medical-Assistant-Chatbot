"""Account-owned profiles and a request-local ORM boundary shared by all read models."""
from time import time
from uuid import UUID
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, ConfigDict
from sqlalchemy import event, select, update, delete
from sqlalchemy.orm import Session, with_loader_criteria
from .dependencies import CurrentAccount, Database
from .models import PatientProfile, Document, PatientArtifact
from .assistant_models import Conversation

router = APIRouter(prefix='/profiles', tags=['profiles'])


@event.listens_for(Session, 'do_orm_execute')
def enforce_profile_scope(state):
    demo_session = state.session.info.get('demo_session_digest')
    state.statement = state.statement.options(
        with_loader_criteria(Conversation, Conversation.demo_session_digest == demo_session, include_aliases=True))
    patient_id = state.session.info.get('patient_id')
    if patient_id is None:
        return
    state.statement = state.statement.options(
        with_loader_criteria(PatientProfile, (PatientProfile.id == patient_id) & PatientProfile.archived_at.is_(None), include_aliases=True),
        with_loader_criteria(Document, Document.patient_id == patient_id, include_aliases=True),
        with_loader_criteria(Conversation, Conversation.patient_id == patient_id, include_aliases=True),
        with_loader_criteria(PatientArtifact, PatientArtifact.patient_id == patient_id, include_aliases=True))


@event.listens_for(Session, 'before_flush')
def assign_profile_scope(db, context, instances):
    for item in db.new:
        if isinstance(item, Conversation):
            item.demo_session_digest = db.info.get('demo_session_digest')
        if isinstance(item, (Conversation, PatientArtifact)) and item.patient_id is None:
            item.patient_id = db.info.get('patient_id')
            # Compatibility for trusted background/import code with one profile.
            if item.patient_id is None:
                choices = db.scalars(select(PatientProfile.id).where(PatientProfile.account_id == item.account_id,
                    PatientProfile.archived_at.is_(None))).all()
                if len(choices) != 1:
                    raise ValueError('An explicit patient profile is required')
                item.patient_id = choices[0]
        if isinstance(item, (Document, Conversation, PatientArtifact)):
            active = db.scalar(select(PatientProfile.id).where(PatientProfile.id == item.patient_id,
                PatientProfile.archived_at.is_(None)).with_for_update())
            if active is None:
                raise HTTPException(409, 'Profile was removed; select another profile')


class ProfileInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra='forbid')
    display_name: str = Field(min_length=1, max_length=80)


def response(profile):
    return {'id': str(profile.id), 'display_name': profile.display_name, 'data_source':profile.data_source}


def owned(db, account_id, identifier):
    profile = db.scalar(select(PatientProfile).where(PatientProfile.id == identifier,
        PatientProfile.account_id == account_id, PatientProfile.archived_at.is_(None)))
    if profile is None:
        raise HTTPException(404, 'Profile not found')
    return profile


@router.get('')
def listing(db: Database, account: CurrentAccount):
    return [response(p) for p in db.scalars(select(PatientProfile).where(
        PatientProfile.account_id == account.id, PatientProfile.archived_at.is_(None))
        .order_by(PatientProfile.created_at, PatientProfile.id))]


@router.post('', status_code=201)
def create(payload: ProfileInput, db: Database, account: CurrentAccount):
    # Serialize concurrent profile creation against the parent account.
    from .models import Account
    db.scalar(select(Account).where(Account.id == account.id).with_for_update())
    if len(listing(db, account)) >= 10:
        raise HTTPException(409, 'Up to ten profiles are supported')
    existing = db.scalars(select(PatientProfile).where(PatientProfile.account_id == account.id)).all()
    created_at = max(int(time()), max((p.created_at for p in existing), default=0) + 1)
    profile = PatientProfile(account_id=account.id, display_name=payload.display_name, created_at=created_at)
    db.add(profile); db.commit()
    return response(profile)


@router.patch('/{identifier}')
def rename(identifier: UUID, payload: ProfileInput, db: Database, account: CurrentAccount):
    profile = owned(db, account.id, identifier)
    profile.display_name = payload.display_name
    db.commit()
    return response(profile)


@router.delete('/{identifier}', status_code=204)
def remove(identifier: UUID, db: Database, account: CurrentAccount):
    from .models import Account
    db.scalar(select(Account).where(Account.id == account.id).with_for_update())
    profile = owned(db, account.id, identifier)
    if len(listing(db, account)) <= 1:
        raise HTTPException(409, 'Keep at least one profile')
    profile.archived_at = int(time())
    db.execute(update(Document).where(Document.patient_id == identifier).values(deleted_at=int(time())))
    db.execute(delete(Conversation).where(Conversation.patient_id == identifier))
    db.execute(delete(PatientArtifact).where(PatientArtifact.patient_id == identifier))
    db.commit()
