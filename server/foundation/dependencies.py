from typing import Annotated
from uuid import UUID
import hashlib
from urllib.parse import urlsplit

from fastapi import Depends, HTTPException, Request
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Account, BrowserSession, PatientProfile


def db_session(request: Request):
    with request.app.state.sessions() as session:
        yield session


Database = Annotated[Session, Depends(db_session)]
BearerToken = Annotated[str | None, Depends(OAuth2PasswordBearer(tokenUrl="/auth/login", auto_error=False))]
SESSION_COOKIE = 'vitaai_session'


def check_browser_origin(request: Request):
    allowed = {request.app.state.settings.allowed_origin}
    configured = urlsplit(request.app.state.settings.allowed_origin)
    # Both documented loopback URLs work in development, with the same port only.
    if configured.scheme == 'http' and configured.hostname in ('localhost','127.0.0.1'):
        alternate = '127.0.0.1' if configured.hostname == 'localhost' else 'localhost'
        allowed.add('http://' + alternate + (f':{configured.port}' if configured.port else ''))
    if request.method not in ('GET', 'HEAD', 'OPTIONS') and request.headers.get('origin') not in allowed:
        raise HTTPException(403, 'Untrusted browser origin')


def current_account(request: Request, db: Database, token: BearerToken) -> Account:
    unauthorized = HTTPException(
        401, "Invalid or expired credentials", headers={"WWW-Authenticate": "Bearer"}
    )
    if token is None:
        secret = request.cookies.get(SESSION_COOKIE, '')
        session = db.get(BrowserSession, hashlib.sha256(secret.encode()).hexdigest()) if secret and len(secret) <= 128 else None
        account = db.get(Account, session.account_id) if session else None
        if account is None or not account.active:
            raise unauthorized
        check_browser_origin(request)
        select_profile(request, db, account)
        return account
    try:
        claims = jwt.decode(
            token,
            request.app.state.settings.secret_key,
            algorithms=["HS256"],
            audience="vitaai-api",
            issuer="vitaai",
            options={
                "require_exp": True, "require_iat": True, "require_sub": True,
                "require_aud": True, "require_iss": True,
            },
        )
        account_id = UUID(claims["sub"])
    except (JWTError, ValueError):
        raise unauthorized from None

    account = db.get(Account, account_id)
    if account is None or not account.active:
        raise unauthorized
    select_profile(request, db, account)
    return account


CurrentAccount = Annotated[Account, Depends(current_account)]


def select_profile(request, db, account):
    path = request.url.path.removeprefix(request.scope.get('root_path', ''))
    if path.startswith(('/auth/', '/profiles')):
        return
    requested = request.headers.get('X-Profile-ID')
    statement = select(PatientProfile.id).where(PatientProfile.account_id == account.id,
        PatientProfile.archived_at.is_(None))
    if requested:
        try: identifier = UUID(requested)
        except ValueError: raise HTTPException(422, 'Invalid profile') from None
        statement = statement.where(PatientProfile.id == identifier)
    identifier = db.scalar(statement.order_by(PatientProfile.created_at, PatientProfile.id).limit(1))
    if identifier is None:
        raise HTTPException(404, 'Profile not found')
    db.info['patient_id'] = identifier
