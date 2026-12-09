from typing import Annotated
from uuid import UUID
import hashlib

from fastapi import Depends, HTTPException, Request
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from sqlalchemy.orm import Session

from .models import Account, BrowserSession


def db_session(request: Request):
    with request.app.state.sessions() as session:
        yield session


Database = Annotated[Session, Depends(db_session)]
BearerToken = Annotated[str | None, Depends(OAuth2PasswordBearer(tokenUrl="/auth/login", auto_error=False))]
SESSION_COOKIE = 'vitaai_session'


def check_browser_origin(request: Request):
    if request.method not in ('GET', 'HEAD', 'OPTIONS') and request.headers.get('origin') != request.app.state.settings.allowed_origin:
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
    return account


CurrentAccount = Annotated[Account, Depends(current_account)]
