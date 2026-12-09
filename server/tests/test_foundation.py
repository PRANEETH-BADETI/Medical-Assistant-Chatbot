from collections import Counter
from io import BytesIO
from pathlib import Path
from time import time
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from jose import jwt
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy import create_engine, inspect, select, text

from server.foundation.models import Account, Document, PatientProfile, ProcessingJob, SignupChallenge
from server.foundation.settings import Settings
from server.foundation.storage import LocalStorage
from server.main import create_app


TEST_PASSWORD = "synthetic test password"
SIGNING_KEY = "testing-only-key-with-more-than-32-bytes"
FIRST_EMAIL = "patient-one@example.com"
SECOND_EMAIL = "patient-two@example.com"


class TestRedis:
    """Test double for API outcomes. Atomicity and TTL need the real Redis smoke test."""

    __test__ = False

    def __init__(self):
        self.counts = Counter()
        self.unavailable = False

    def eval(self, script, key_count, key, window):
        self.ping()
        self.counts[key] += 1
        return self.counts[key]

    def ping(self):
        if self.unavailable:
            raise RedisConnectionError("test double unavailable")
        return True

    def close(self):
        pass


@pytest.fixture
def database(tmp_path, monkeypatch):
    url = f"sqlite:///{(tmp_path / 'foundation.sqlite3').as_posix()}"
    monkeypatch.setenv("DATABASE_URL", url)
    return url


@pytest.fixture
def client(database, tmp_path):
    command.upgrade(Config("alembic.ini"), "head")
    app = create_app(
        Settings(database, "redis://localhost", SIGNING_KEY, tmp_path / "private",
                 "http://localhost:5173", "localhost", 1025, "vitaai@example.com")
    )
    codes = {}
    app.state.redis.close()
    app.state.redis = TestRedis()
    app.state.deliver_code = lambda settings, email, code: codes.update({email: code})
    with TestClient(app) as api:
        yield api, codes


def register(api, email):
    return api.post("/auth/register", json={"email": email, "password": TEST_PASSWORD})


def verify(api, email, code):
    return api.post("/auth/verify", json={"email": email, "otp": code})


def login(api, email):
    return api.post("/auth/login", data={"username": email, "password": TEST_PASSWORD})


def signup(api, codes, email):
    assert register(api, email).status_code == 202
    assert verify(api, email, codes[email]).status_code == 204
    response = login(api, email)
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_migration_preserves_legacy_table(database):
    engine = create_engine(database)
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE users (id INTEGER PRIMARY KEY)"))
        connection.execute(text("INSERT INTO users VALUES (42)"))
    config = Config("alembic.ini")
    command.upgrade(config, "head")
    assert "vitaai_documents" in inspect(engine).get_table_names()
    command.downgrade(config, "base")
    assert "vitaai_documents" not in inspect(engine).get_table_names()
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT id FROM users")) == 42
    engine.dispose()


def test_signup_requires_email_verification_and_otp_cannot_be_reused(client):
    api, codes = client
    assert register(api, FIRST_EMAIL.upper()).status_code == 202
    assert login(api, FIRST_EMAIL).status_code == 401
    real_code = codes[FIRST_EMAIL]
    wrong_code = f"{(int(real_code) + 1) % 1_000_000:06}"
    with api.app.state.sessions() as db:
        challenge = db.get(SignupChallenge, FIRST_EMAIL)
        assert challenge.code_digest != real_code
        assert TEST_PASSWORD not in challenge.password_hash
    assert verify(api, FIRST_EMAIL, wrong_code).status_code == 400
    assert verify(api, FIRST_EMAIL, real_code).status_code == 204
    assert verify(api, FIRST_EMAIL, real_code).status_code == 400
    token = login(api, FIRST_EMAIL).json()["access_token"]
    me = api.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["email"] == FIRST_EMAIL
    with api.app.state.sessions() as db:
        profile = db.scalar(select(PatientProfile))
        assert str(profile.account_id) == me.json()["id"]


def test_rate_limit_and_cache_control(client):
    api, _ = client
    assert register(api, FIRST_EMAIL).status_code == 202
    response = register(api, FIRST_EMAIL)
    assert response.status_code == 429
    assert response.headers["retry-after"] == "60"
    assert "no-store" in response.headers["cache-control"]


def test_redis_failure_denies_auth_and_readiness(client):
    api, _ = client
    api.app.state.redis.unavailable = True
    assert api.get("/health").json() == {"status": "ok"}
    assert api.get("/ready").status_code == 503
    assert register(api, FIRST_EMAIL).status_code == 503


def test_expired_and_disabled_accounts_are_denied(client):
    api, codes = client
    current = signup(api, codes, FIRST_EMAIL)
    identity = api.get("/auth/me", headers=current).json()["id"]
    now = int(time())
    expired = jwt.encode(
        {"sub": identity, "iss": "vitaai", "aud": "vitaai-api", "iat": now - 60, "exp": now - 1},
        SIGNING_KEY, algorithm="HS256",
    )
    assert api.get("/auth/me", headers={"Authorization": f"Bearer {expired}"}).status_code == 401
    missing_audience = jwt.encode(
        {"sub": identity, "iss": "vitaai", "iat": now, "exp": now + 60},
        SIGNING_KEY, algorithm="HS256",
    )
    assert api.get("/auth/me", headers={"Authorization": f"Bearer {missing_audience}"}).status_code == 401
    with api.app.state.sessions.begin() as db:
        db.scalar(select(Account).where(Account.email == FIRST_EMAIL)).active = False
    assert api.get("/auth/me", headers=current).status_code == 401
    assert login(api, FIRST_EMAIL).status_code == 401


def test_second_account_cannot_list_read_download_or_track_first_accounts_document(client):
    api, codes = client
    owner = signup(api, codes, FIRST_EMAIL)
    visitor = signup(api, codes, SECOND_EMAIL)
    with api.app.state.sessions.begin() as db:
        patient = db.scalar(select(PatientProfile).join(Account).where(Account.email == FIRST_EMAIL))
        document = Document(patient_id=patient.id, filename="synthetic.pdf")
        db.add(document)
        db.flush()
        job = ProcessingJob(document_id=document.id)
        db.add(job)
        db.flush()
        document_id, job_id = document.id, job.id
    api.app.state.storage.save(document_id, BytesIO(b"%PDF-1.7 synthetic fixture"))

    assert len(api.get("/documents", headers=owner).json()) == 1
    assert api.get("/documents", headers=visitor).json() == []
    created = api.post("/conversations", headers=owner)
    assert created.status_code == 201
    assert api.get("/overview").status_code == 401
    overview = api.get("/overview", headers=owner)
    assert {field: overview.json()[field] for field in ("reports", "processing", "conversations")} == {
        "reports": 1, "processing": 1, "conversations": 1,
    }
    assert "no-store" in overview.headers["cache-control"]
    other = api.get("/overview", headers=visitor).json()
    assert all(other[field] == 0 for field in ("reports", "processing", "conversations", "results", "above", "below"))
    assert other["findings"] == [] and other["latest_summary"] is None
    paths = (
        f"/documents/{document_id}",
        f"/documents/{document_id}/download",
        f"/jobs/{job_id}",
    )
    for path in paths:
        assert api.get(path, headers=owner).status_code == 200
        assert api.get(path, headers=visitor).status_code == 404
        assert api.get(path).status_code == 401
    download = api.get(paths[1], headers=owner)
    assert download.content == b"%PDF-1.7 synthetic fixture"
    assert download.headers["content-disposition"].startswith("attachment")


def test_legacy_routes_are_absent_and_errors_hide_input(client):
    api, _ = client
    paths = api.get("/openapi.json").json()["paths"]
    assert all(not path.startswith(("/upload_files", "/chat", "/ask")) for path in paths)
    response = api.post("/auth/register", json={"email": FIRST_EMAIL, "password": "private"})
    assert response.status_code == 422
    assert response.json() == {"detail": "Invalid request"}


def test_storage_rejects_collisions_and_cleans_up_failed_copy(tmp_path):
    storage = LocalStorage(tmp_path)
    first = uuid4()
    storage.save(first, BytesIO(b"synthetic"))
    with pytest.raises(FileExistsError):
        storage.save(first, BytesIO(b"other data"))
    assert storage.path(first).read_bytes() == b"synthetic"

    class InterruptedCopy:
        def read(self, size):
            raise OSError("interrupted")

    with pytest.raises(OSError):
        storage.save(uuid4(), InterruptedCopy())
    assert list(Path(tmp_path).iterdir()) == [storage.path(first)]



def test_browser_session_persists_without_token_expiry_and_logout_revokes_it(client):
    from server.foundation.models import BrowserSession
    import hashlib
    api,codes=client
    signup(api,codes,FIRST_EMAIL)
    origin={'Origin':'http://localhost:5173'}
    response=api.post('/auth/browser-session',headers=origin,data={'username':FIRST_EMAIL,'password':TEST_PASSWORD})
    assert response.status_code==200 and 'access_token' not in response.json()
    cookie=api.cookies.get('vitaai_session')
    assert 'HttpOnly' in response.headers['set-cookie'] and 'SameSite=strict' in response.headers['set-cookie']
    with api.app.state.sessions.begin() as db:
        session=db.get(BrowserSession,hashlib.sha256(cookie.encode()).hexdigest())
        assert session and session.digest!=cookie
        session.created_at=1  # No age-based expiry in browser-session authentication.
    assert api.get('/auth/me').json()['email']==FIRST_EMAIL
    assert api.post('/auth/logout',headers=origin).status_code==204
    api.cookies.set('vitaai_session',cookie)
    assert api.get('/auth/me').status_code==401


def test_cookie_auth_requires_exact_origin_for_mutations_and_denies_disabled_accounts(client):
    from server.foundation.models import Account
    api,codes=client
    signup(api,codes,FIRST_EMAIL)
    body={'username':FIRST_EMAIL,'password':TEST_PASSWORD}
    assert api.post('/auth/browser-session',data=body).status_code==403
    assert api.post('/auth/browser-session',headers={'Origin':'https://evil.example'},data=body).status_code==403
    origin={'Origin':'http://localhost:5173'}
    assert api.post('/auth/browser-session',headers=origin,data=body).status_code==200
    assert api.post('/conversations',json={}).status_code==403
    assert api.post('/conversations',headers={'Origin':'https://evil.example'},json={}).status_code==403
    assert api.post('/conversations',headers=origin,json={}).status_code==201
    assert api.post('/auth/logout').status_code==403
    with api.app.state.sessions.begin() as db:
        db.scalar(select(Account).where(Account.email==FIRST_EMAIL)).active=False
    assert api.get('/auth/me').status_code==401
    assert api.post('/auth/logout',headers=origin).status_code==204


def test_browser_relogin_rotates_session_and_https_cookie_is_secure(client):
    from dataclasses import replace
    from server.foundation.models import BrowserSession
    api,codes=client
    signup(api,codes,FIRST_EMAIL)
    api.app.state.settings=replace(api.app.state.settings,allowed_origin='https://vitaai.example')
    api.base_url='https://testserver'
    origin={'Origin':'https://vitaai.example'}
    body={'username':FIRST_EMAIL,'password':TEST_PASSWORD}
    first=api.post('/auth/browser-session',headers=origin,data=body)
    assert first.status_code==200 and '; Secure' in first.headers['set-cookie']
    old=api.cookies.get('vitaai_session')
    assert api.get('/auth/me').status_code==200
    assert api.post('/auth/browser-session',headers=origin,data=body).status_code==200
    assert old!=api.cookies.get('vitaai_session')
    with api.app.state.sessions() as db: assert len(db.scalars(select(BrowserSession)).all())==1
