from typing import Annotated
from uuid import UUID

from fastapi import Depends, HTTPException, Request
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError, jwt
from sqlalchemy.orm import Session

from .models import Account


def db_session(request: Request):
    with request.app.state.sessions() as session:
        yield session


Database = Annotated[Session, Depends(db_session)]
BearerToken = Annotated[str, Depends(OAuth2PasswordBearer(tokenUrl="/auth/login"))]


def current_account(request: Request, db: Database, token: BearerToken) -> Account:
    unauthorized = HTTPException(
        401, "Invalid or expired credentials", headers={"WWW-Authenticate": "Bearer"}
    )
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
