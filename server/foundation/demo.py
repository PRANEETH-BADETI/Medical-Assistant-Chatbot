"""Public access is limited to one explicitly marked, deidentified demo profile."""
import re
from time import time

from fastapi import HTTPException
from sqlalchemy import delete, select

from .models import Account, BrowserSession, Document, PatientProfile

DATA_SOURCE = "mimic-iv-demo/2.2"
DEMO_SECONDS = 86400


def sample_profile(db):
    candidates = db.scalars(select(PatientProfile).join(Account).where(
        PatientProfile.data_source == DATA_SOURCE,
        PatientProfile.archived_at.is_(None), Account.active.is_(True),
        select(Document.id).where(Document.patient_id == PatientProfile.id,
                                  Document.deleted_at.is_(None),
                                  Document.status.in_(("ready", "needs_review"))).exists(),
    ).limit(2)).all()
    # Fail closed if source configuration is ambiguous. No ordinary user can set
    # the trusted data_source field through profile creation or editing APIs.
    return candidates[0] if len(candidates) == 1 else None


def authorize_demo(request, db, session):
    if session.created_at + DEMO_SECONDS <= time():
        raise HTTPException(401, "Demo session ended. Choose Try demo to start again.")
    profile = db.get(PatientProfile, session.demo_profile_id)
    if profile is None or profile.archived_at is not None or profile.data_source != DATA_SOURCE:
        raise HTTPException(401, "Demo is unavailable")
    requested = request.headers.get("X-Profile-ID")
    if requested and requested != str(profile.id):
        raise HTTPException(404, "Profile not found")
    path = request.url.path.removeprefix(request.scope.get("root_path", ""))
    chat_write = (request.method == "POST" and (path == "/conversations" or
                  re.fullmatch(r"/conversations/[0-9a-fA-F-]{36}/messages", path)))
    chat_delete = request.method == "DELETE" and re.fullmatch(r"/conversations/[0-9a-fA-F-]{36}", path)
    if request.method not in ("GET", "HEAD", "OPTIONS") and not (chat_write or chat_delete):
        raise HTTPException(403, "Demo reports are read-only. Create an account to upload your own reports.")
    request.state.demo = True
    db.info["patient_id"] = profile.id
    db.info["demo_session_digest"] = session.digest


def clean_demo_sessions(db):
    db.execute(delete(BrowserSession).where(BrowserSession.demo_profile_id.is_not(None),
                                         BrowserSession.created_at <= int(time()) - DEMO_SECONDS))
    db.commit()
