import hashlib
import json
import hmac
import secrets
import smtplib
from email.message import EmailMessage
from time import time
from urllib.request import ProxyHandler, Request as HTTPRequest, build_opener
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.security import OAuth2PasswordRequestForm
from jose import jwt
from pydantic import BaseModel, EmailStr, Field
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from .dependencies import CurrentAccount, Database, SESSION_COOKIE, check_browser_origin
from .models import Account, PatientProfile, SignupChallenge, BrowserSession


TOKEN_SECONDS = 1800
OTP_SECONDS = 600
router = APIRouter(prefix="/auth", tags=["accounts"])

# INCR and EXPIRE execute together so an interrupted request cannot leave a permanent counter.
COUNT_REQUEST = """
local count = redis.call('INCR', KEYS[1])
if count == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end
return count
"""


def password_digest(password: str, salt: bytes) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=2**15, r=8, p=3, maxmem=64 * 1024**2)


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    return f"scrypt${salt.hex()}${password_digest(password, salt).hex()}"


def password_matches(password: str, stored: str) -> bool:
    _, salt, digest = stored.split("$")
    return hmac.compare_digest(password_digest(password, bytes.fromhex(salt)).hex(), digest)


def fingerprint(secret: str, purpose: str, value: str) -> str:
    return hmac.new(secret.encode(), f"{purpose}:{value}".encode(), "sha256").hexdigest()


def normalized_email(value: str) -> str:
    email = value.strip().casefold()
    if len(email) > 254:
        raise HTTPException(422, "Invalid email address")
    return email


def rate_limit(request: Request, operation: str, email: str, email_limit: int) -> None:
    state = request.app.state
    address = request.client.host if request.client else "unknown"
    limits = ((f"peer:{address}", 30), (f"email:{email}", email_limit))
    try:
        for identity, limit in limits:
            key = fingerprint(state.settings.secret_key, f"rate:{operation}", identity)
            if state.redis.eval(COUNT_REQUEST, 1, f"vitaai:rate:{key}", 60) > limit:
                raise HTTPException(429, "Too many attempts", headers={"Retry-After": "60"})
    except RedisError:
        raise HTTPException(503, "Authentication temporarily unavailable") from None


def deliver_code(settings, recipient: str, code: str) -> None:
    content = f"Your verification code is {code}. It expires in 10 minutes."
    if settings.email_provider == "brevo":
        if not settings.brevo_api_key or not settings.brevo_from_email:
            raise OSError("Brevo sender is not configured")
        from .answering import NoRedirect

        payload = {
            "sender": {"name": "VitaAI", "email": settings.brevo_from_email},
            "to": [{"email": recipient}], "subject": "VitaAI verification code", "textContent": content,
        }
        if settings.brevo_sandbox:
            payload["headers"] = {"X-Sib-Sandbox": "drop"}
        request = HTTPRequest("https://api.brevo.com/v3/smtp/email", data=json.dumps(payload).encode(),
                              method="POST", headers={
            "Content-Type": "application/json", "api-key": settings.brevo_api_key,
            "User-Agent": "VitaAI-Integration/2.0",
        })
        with build_opener(ProxyHandler({}), NoRedirect).open(request, timeout=8):
            return
    if settings.email_provider != "mailpit":
        raise OSError("Unknown email provider")
    message = EmailMessage()
    message["From"] = settings.mail_from
    message["To"] = recipient
    message["Subject"] = "VitaAI verification code"
    message.set_content(content)
    with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=5) as smtp:
        smtp.send_message(message)


class Signup(BaseModel):
    email: EmailStr
    password: str = Field(min_length=12, max_length=256)


class Verification(BaseModel):
    email: EmailStr
    otp: str = Field(pattern=r"^[0-9]{6}$")


@router.post("/register", status_code=202)
def register(payload: Signup, request: Request, db: Database):
    email = normalized_email(payload.email)
    rate_limit(request, "register", email, 1)
    response = {"message": "Verification requested"}
    if db.scalar(select(Account.id).where(Account.email == email)) is not None:
        return response

    settings = request.app.state.settings
    nonce = uuid4()
    code = f"{secrets.randbelow(1_000_000):06}"
    challenge = SignupChallenge(
        email=email,
        nonce=nonce,
        password_hash=hash_password(payload.password),
        code_digest=fingerprint(settings.secret_key, "signup", f"{nonce}:{code}"),
        expires_at=int(time()) + OTP_SECONDS,
        failed_attempts=0,
    )
    try:
        db.merge(challenge)
        db.commit()
    except IntegrityError:
        db.rollback()
        return response
    try:
        request.app.state.deliver_code(settings, email, code)
    except (OSError, smtplib.SMTPException):
        raise HTTPException(503, "Email delivery temporarily unavailable") from None
    return response


@router.post("/verify", status_code=204)
def verify(payload: Verification, request: Request, db: Database):
    email = normalized_email(payload.email)
    rate_limit(request, "verify", email, 5)
    challenge = db.scalar(
        select(SignupChallenge).where(SignupChallenge.email == email).with_for_update()
    )
    if challenge is None or challenge.expires_at <= time() or challenge.failed_attempts >= 5:
        raise HTTPException(400, "Invalid or expired verification code")
    expected = fingerprint(
        request.app.state.settings.secret_key, "signup", f"{challenge.nonce}:{payload.otp}"
    )
    if not hmac.compare_digest(expected, challenge.code_digest):
        challenge.failed_attempts += 1
        db.commit()
        raise HTTPException(400, "Invalid or expired verification code")

    account = Account(email=email, password_hash=challenge.password_hash)
    try:
        db.add(account)
        db.flush()
        db.add(PatientProfile(account_id=account.id))
        db.delete(challenge)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(400, "Invalid or expired verification code") from None
    return Response(status_code=204)


@router.post("/login")
def login(form: Annotated[OAuth2PasswordRequestForm, Depends()], request: Request, db: Database):
    if len(form.username) > 254 or len(form.password) > 256:
        raise HTTPException(401, "Invalid credentials")
    email = normalized_email(form.username)
    rate_limit(request, "login", email, 8)
    account = db.scalar(select(Account).where(Account.email == email))
    stored = account.password_hash if account is not None else request.app.state.dummy_password
    if not password_matches(form.password, stored) or account is None or not account.active:
        raise HTTPException(401, "Invalid credentials", headers={"WWW-Authenticate": "Bearer"})

    now = int(time())
    token = jwt.encode(
        {"sub": str(account.id), "iss": "vitaai", "aud": "vitaai-api",
         "iat": now, "exp": now + TOKEN_SECONDS},
        request.app.state.settings.secret_key,
        algorithm="HS256",
    )
    return {"access_token": token, "token_type": "bearer"}


@router.get("/me")
def me(account: CurrentAccount, request: Request):
    if getattr(request.state, 'demo', False):
        return {"id": "demo", "email": "Demo visitor", "demo": True}
    return {"id": account.id, "email": account.email, "demo": False}


@router.get('/demo')
def demo_status(db: Database):
    from .demo import sample_profile
    return {"available": sample_profile(db) is not None}


@router.post('/demo-session')
def demo_login(request: Request, response: Response, db: Database):
    from .demo import sample_profile, clean_demo_sessions, DEMO_SECONDS
    check_browser_origin(request)
    rate_limit(request, 'demo-login', 'public-demo', 30)
    clean_demo_sessions(db)
    profile = sample_profile(db)
    if profile is None:
        raise HTTPException(503, 'Demo is temporarily unavailable. Please try again later.')
    # A fresh opaque session isolates chat while reusing the read-only reports.
    secret = secrets.token_urlsafe(48)
    db.add(BrowserSession(digest=hashlib.sha256(secret.encode()).hexdigest(),
                          account_id=profile.account_id, demo_profile_id=profile.id))
    db.commit()
    response.set_cookie(SESSION_COOKIE, secret, httponly=True,
                        secure=request.app.state.settings.allowed_origin.startswith('https://'),
                        samesite='strict', max_age=DEMO_SECONDS, path='/')
    return {'authenticated': True, 'demo': True}


@router.post('/browser-session')
def browser_login(form: Annotated[OAuth2PasswordRequestForm, Depends()], request: Request, response: Response, db: Database):
    check_browser_origin(request)
    result = login(form, request, db)
    claims = jwt.decode(result['access_token'], request.app.state.settings.secret_key,
                        algorithms=['HS256'], audience='vitaai-api', issuer='vitaai')
    # Re-login replaces this browser's previous session, without affecting other devices.
    old = request.cookies.get(SESSION_COOKIE, '')
    if old:
        previous = db.get(BrowserSession, hashlib.sha256(old.encode()).hexdigest())
        if previous: db.delete(previous)
    secret = secrets.token_urlsafe(48)
    from uuid import UUID
    db.add(BrowserSession(digest=hashlib.sha256(secret.encode()).hexdigest(), account_id=UUID(claims['sub'])))
    db.commit()
    response.set_cookie(SESSION_COOKIE, secret, httponly=True, secure=request.app.state.settings.allowed_origin.startswith('https://'),
                        samesite='strict', max_age=400 * 86400, path='/')
    return {'authenticated': True}


@router.post('/logout', status_code=204)
def browser_logout(request: Request, response: Response, db: Database):
    check_browser_origin(request)
    secret = request.cookies.get(SESSION_COOKIE, '')
    if secret:
        session = db.get(BrowserSession, hashlib.sha256(secret.encode()).hexdigest())
        if session: db.delete(session)
        db.commit()
    response.delete_cookie(SESSION_COOKIE, path='/', httponly=True,
                           secure=request.app.state.settings.allowed_origin.startswith('https://'), samesite='strict')
