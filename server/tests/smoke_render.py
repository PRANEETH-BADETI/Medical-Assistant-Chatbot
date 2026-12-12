"""Offline container probe. Run with /checks mounted and no network or secrets.

This verifies the real single-process runner, routes and parser under a memory
limit. Redis/mail are explicit test doubles and no AI provider is enabled.
"""
import os
import resource
from collections import Counter
from pathlib import Path
from time import monotonic, sleep

from fastapi.testclient import TestClient

from server.main import create_app
from server.hosted import wrap_app
from server.foundation.models import Base
from document_fixtures import report_pdf, raster_reports


os.environ.update(DATABASE_URL="sqlite:////tmp/render-smoke.sqlite3",
                  SECRET_KEY="synthetic-container-test-secret-over-32-bytes",
                  AI_PROVIDER="extractive", JOB_RUNNER="embedded",
                  STORAGE_ROOT="/tmp/render-originals", EMBEDDING_PROVIDER="local")


class FakeRedis:
    def __init__(self):
        self.counts = Counter()

    def eval(self, script, key_count, key, window):
        self.counts[key] += 1
        return self.counts[key]

    def ping(self):
        return True

    def close(self):
        pass


api = create_app()
with api.state.sessions() as db:
    Base.metadata.create_all(db.get_bind())
api.state.redis.close()
api.state.redis = FakeRedis()
codes = {}
api.state.deliver_code = lambda settings, email, code: codes.update({email: code})
with TestClient(wrap_app(api, Path("/app/client/dist")),
                base_url="http://localhost:5173", headers={"Origin": "http://localhost:5173"}) as client:
    assert client.get("/").status_code == 200
    assert client.get("/records", headers={"accept": "text/html"}).status_code == 200
    assert client.get("/vitaai.png").status_code == 200
    assert client.get("/api/ready").json()["status"] == "ready"
    email, password = "render-smoke@example.com", "synthetic-test-password"
    assert client.post("/api/auth/register", json={"email": email, "password": password}).status_code == 202
    assert client.post("/api/auth/verify", json={"email": email, "otp": codes[email]}).status_code == 204
    assert client.post("/api/auth/browser-session", data={"username": email, "password": password}).status_code == 200
    scanned, png, _ = raster_reports()
    for filename, body, media in [
        ("synthetic.txt", b"Synthetic Laboratory Report\nGlucose | 110 | mg/dL | 70 - 100", "text/plain"),
        ("synthetic.pdf", report_pdf(), "application/pdf"),
        ("synthetic.png", png, "image/png"),
        ("synthetic-scanned.pdf", scanned, "application/pdf"),
    ]:
        started = monotonic()
        response = client.post("/api/documents", files={"file": (filename, body, media)})
        assert response.status_code == 202, response.text
        receipt = response.json()
        path = "/api/jobs/" + receipt["job"]["id"]
        while monotonic() - started < 120:
            job = client.get(path).json()
            if job["status"] not in ("queued", "processing"):
                break
            sleep(1)
        assert job["status"] in ("ready", "needs_review"), job
        extraction = client.get("/api/documents/" + receipt["document"]["id"] + "/extraction").json()
        assert extraction["results"], extraction
        print(filename, job["status"], round(monotonic()-started, 2), "seconds", flush=True)
        assert client.delete("/api/documents/"+receipt["document"]["id"]).status_code == 204
    print("API peak RSS MiB:", round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024, 1), flush=True)
    print("Parser child peak RSS MiB:", round(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss/1024, 1), flush=True)
print("Render offline smoke passed; AI/mail/Redis live integration not tested.")
