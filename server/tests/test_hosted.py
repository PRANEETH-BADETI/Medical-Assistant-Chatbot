from time import time
from uuid import UUID

from fastapi.testclient import TestClient

from server.foundation.models import ProcessingJob
from server.foundation.web_jobs import run_cycle
from server.hosted import wrap_app
from server.tests.test_foundation import FIRST_EMAIL, SECOND_EMAIL, client, database, signup


def test_single_service_routes_keep_api_auth_and_spa_separate(client, tmp_path):
    api, codes = client
    owner = signup(api, codes, FIRST_EMAIL)
    (tmp_path / "index.html").write_text("<h1>VitaAI test shell</h1>", encoding="utf-8")
    (tmp_path / "asset.js").write_text("// synthetic asset", encoding="utf-8")
    with TestClient(wrap_app(api.app, tmp_path)) as hosted:
        assert hosted.get("/api/health").json() == {"status": "ok"}
        assert hosted.get("/api/documents").status_code == 401
        response = hosted.get("/api/documents", headers=owner)
        assert response.json() == []
        assert response.headers["cache-control"] == "private, no-store"
        second = hosted.post("/api/profiles", headers=owner, json={"display_name": "Family"})
        assert second.status_code == 201
        assert len(hosted.get("/api/profiles", headers=owner).json()) == 2
        assert hosted.patch("/api/profiles/" + second.json()["id"], headers=owner,
                            json={"display_name": "Parent"}).status_code == 200
        assert hosted.get("/records/deep-link", headers={"Accept": "text/html"}).text == "<h1>VitaAI test shell</h1>"
        assert hosted.get("/asset.js").text == "// synthetic asset"
        assert hosted.get("/missing.js").status_code == 404
        assert hosted.get("/api/missing", headers={"Accept": "text/html"}).status_code == 404


def test_embedded_jobs_recover_expired_attempt_and_preserve_ownership(client):
    api, codes = client
    owner = signup(api, codes, FIRST_EMAIL)
    other = signup(api, codes, SECOND_EMAIL)
    body = b"Synthetic Laboratory Report\nReport date: 2026-01-15\nGlucose | 110 | mg/dL | 70 - 100\n"
    receipt = api.post("/documents", headers=owner,
                       files={"file": ("synthetic.txt", body, "text/plain")}).json()
    job_id = UUID(receipt["job"]["id"])
    doc_id = receipt["document"]["id"]
    sessions, storage = api.app.state.sessions, api.app.state.storage
    with sessions.begin() as db:
        job = db.get(ProcessingJob, job_id)
        job.status = "processing"
        job.attempts = 1
        job.lease_until = int(time()) - 1
    # Real parser/database/storage, no AI provider and no external requests.
    run_cycle(sessions, storage, None, None, None)
    with sessions() as db:
        job = db.get(ProcessingJob, job_id)
        assert job.status == "ready"
        assert job.attempts == 2
    results = api.get(f"/documents/{doc_id}/extraction", headers=owner).json()["results"]
    assert results[0]["extracted"]["value"] == "110"
    assert api.get(f"/documents/{doc_id}", headers=other).status_code == 404
    assert api.delete(f"/documents/{doc_id}", headers=owner).status_code == 204
    run_cycle(sessions, storage, None, None, None)
    assert not storage.path(UUID(doc_id)).exists()
    assert api.get(f"/documents/{doc_id}", headers=owner).status_code == 404
