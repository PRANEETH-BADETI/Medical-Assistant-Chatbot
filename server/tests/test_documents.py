import shutil
from itertools import chain, repeat
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import sessionmaker

from server.foundation import extraction, ingestion, processing
from server.foundation.extraction import Extraction, ExtractionError, Page, lab_rows, range_flag
from server.foundation.models import Account, Document, DocumentPage, LabResult, PatientProfile, ProcessingJob
from server.tests.document_fixtures import report_pdf
from server.tests.test_foundation import FIRST_EMAIL, SECOND_EMAIL, client, database, signup


def upload(api, token, data=None, filename="synthetic.pdf", media="application/pdf"):
    return api.post(
        "/documents", headers=token, files={"file": (filename, report_pdf() if data is None else data, media)}
    )


def test_retry_analysis_replaces_pages_without_creating_another_report(client):
    api, codes = client
    owner = signup(api, codes, FIRST_EMAIL)
    other = signup(api, codes, SECOND_EMAIL)
    receipt = upload(api, owner).json()
    document_id = receipt["document"]["id"]
    job_id = receipt["job"]["id"]
    sessions = api.app.state.sessions
    storage = api.app.state.storage
    job = f"/jobs/{job_id}"
    path = f"/documents/{document_id}/extraction"

    def parser_only(*args):
        return Extraction("unknown", None, [Page(1, "Synthetic fallback", "native", True)], [], True,
                          {"status": "partially_analyzed", "retryable": True})

    processing.process_job(sessions, storage, UUID(job_id), analyze=parser_only)
    assert api.get(path, headers=owner).json()["can_retry_analysis"] is True
    assert api.post(f"{job}/retry", headers=other).status_code == 404
    assert api.post(f"{job}/retry", headers=owner).json()["status"] == "queued"
    processing.process_job(sessions, storage, UUID(job_id))
    result = api.get(path, headers=owner).json()
    assert result["document"]["id"] == document_id
    assert result["can_retry_analysis"] is False
    assert len(result["pages"]) == 1 and "Laboratory" in result["pages"][0]["text"]
    assert result["results"][0]["extracted"]["value"] == "01.20"
    assert api.post(f"{job}/retry", headers=owner).status_code == 409


@pytest.mark.parametrize(
    ("value", "reference", "expected"),
    [
        ("01.20", "1.0 - 2.0", "within"),
        ("-0.1", "0 - 5", "below"),
        ("2.001", "1–2", "above"),
        ("1.20", "< 1.20", "above"),
        ("1.20", "≤ 1.20", "within"),
        ("< 2", "1 - 2", "indeterminate"),
        ("2", "4 - 1", "indeterminate"),
        ("Negative", None, "unavailable"),
    ],
)
def test_range_flags_use_only_printed_values(value, reference, expected):
    assert range_flag(value, reference) == expected


def test_ocr_rows_preserve_comparator_unit_and_uncertainty():
    page = Page(2, "Synthetic analyte | ≤ 02.40 | µg/L | 1.0 - 2.0", "ocr", True)
    rows, ambiguous = lab_rows(page)
    assert not ambiguous
    number, source, field, uncertain = rows[0]
    assert (number, source, uncertain) == (2, page.text, True)
    assert field["value"] == "≤ 02.40"
    assert field["unit"] == "µg/L"
    assert field["comparator"] == "≤"
    assert field["range_flag"] == "indeterminate"


def test_unknown_layout_and_pdf_page_limit_are_visible(monkeypatch, tmp_path):
    page = Page(1, "Demo analyte  01.20  mg/dL  1 - 2\nOther analyte   invalid   mg/dL   1 - 2", "native", False)
    rows, ambiguous = lab_rows(page)
    assert len(rows) == 1
    assert ambiguous

    def pdf_info_only(deadline, command, *args):
        assert command == "pdfinfo"
        return f"Pages: {extraction.MAX_PAGES + 1}", False

    monkeypatch.setattr(extraction, "run_tool", pdf_info_only)
    with pytest.raises(ExtractionError, match="page_limit"):
        extraction.pdf_pages(tmp_path / "synthetic.pdf", 0)


def test_day_one_document_survives_the_document_migration(database):
    config = Config("alembic.ini")
    command.upgrade(config, "0001_foundation")
    engine = create_engine(database)
    account_id, patient_id, document_id, job_id = uuid4(), uuid4(), uuid4(), uuid4()
    with engine.begin() as connection:
        connection.execute(Account.__table__.insert().values(
            id=account_id, email=FIRST_EMAIL, password_hash="synthetic", active=True
        ))
        connection.execute(text('INSERT INTO vitaai_patient_profiles (id, account_id) VALUES (:id, :account)'),
                           {'id':patient_id.hex, 'account':account_id.hex})
        connection.execute(text(
            "INSERT INTO vitaai_documents (id, patient_id, filename, status) "
            "VALUES (:id, :patient, 'existing.pdf', 'ready')"
        ), {"id": document_id.hex, "patient": patient_id.hex})
        connection.execute(text(
            "INSERT INTO vitaai_processing_jobs (id, document_id, status) "
            "VALUES (:id, :document, 'queued')"
        ), {"id": job_id.hex, "document": document_id.hex})
    command.upgrade(config, "head")
    with engine.connect() as connection:
        row = connection.execute(select(Document).where(Document.id == document_id)).one()
        assert (row.filename, row.status, row.media_type, row.deleted_at) == ("existing.pdf", "ready", None, None)
    sessions = sessionmaker(engine)
    assert processing.jobs_to_dispatch(sessions) == []
    assert processing.claim(sessions, job_id) is None
    engine.dispose()


def test_upload_size_signature_name_and_auth(client, monkeypatch):
    api, codes = client
    owner = signup(api, codes, FIRST_EMAIL)
    assert upload(api, {}, data=b"%PDF-abc").status_code == 401
    assert upload(api, owner, data=b"plain text").status_code == 415
    assert upload(api, owner, filename="other.txt").status_code == 415
    assert upload(api, owner, filename="../synthetic.pdf").status_code == 400
    assert upload(api, owner, media="image/png").status_code == 415
    monkeypatch.setattr(ingestion, "MAX_FILE_BYTES", 12)
    assert upload(api, owner).status_code == 413
    declared = api.post(
        "/documents",
        headers={**owner, "Content-Length": str(ingestion.MAX_REQUEST_BYTES + 1)},
        files={"file": ("a.pdf", report_pdf(), "application/pdf")},
    )
    assert declared.status_code == 413
    preamble = b'--bound\r\nContent-Disposition: form-data; name="file"; filename="a.pdf"\r\n\r\n'
    chunked = api.post(
        "/documents",
        headers={**owner, "Content-Type": "multipart/form-data; boundary=bound"},
        content=chain([preamble], repeat(b"a" * (1024 * 1024), 11), [b"\r\n--bound--\r\n"]),
    )
    assert chunked.status_code == 413
    assert api.get("/documents", headers=owner).json() == []


def test_search_and_recency_only_include_owned_reports(client, monkeypatch):
    api, codes = client
    owner = signup(api, codes, FIRST_EMAIL)
    other = signup(api, codes, SECOND_EMAIL)
    clock = iter([1000, 2000, 3000])
    monkeypatch.setattr("server.foundation.models.time", lambda: next(clock))
    older = upload(api, owner, filename="Older.pdf").json()["document"]
    newer = upload(api, owner, filename="New_Report.pdf", data=report_pdf() + b"\n").json()
    upload(api, other, filename="New_Report.pdf")

    def reports(**params):
        return api.get("/documents", headers=owner, params=params).json()

    assert [item["uploaded_at"] for item in reports()] == [2000, 1000]
    assert reports(q="NEW_") == [newer["document"]]
    assert reports(q="%") == []
    assert reports(status="ready") == []
    assert reports(limit=1, offset=1) == [older]
    path = f"/documents/{newer['document']['id']}"
    assert api.get(path, headers=owner).json()["job"] == newer["job"]
    assert api.get(path, headers=other).status_code == 404


@pytest.mark.skipif(
    not shutil.which("pdfinfo") or not shutil.which("pdftotext"), reason="Poppler required",
)
def test_native_report_review_idempotency_and_delete(client):
    api, codes = client
    owner = signup(api, codes, FIRST_EMAIL)
    other = signup(api, codes, SECOND_EMAIL)
    first = upload(api, owner)
    assert first.status_code == 202, first.text
    accepted = first.json()
    assert upload(api, owner, filename="second-name.pdf").json() == accepted
    assert upload(api, other).json()["document"]["id"] != accepted["document"]["id"]
    doc = accepted["document"]["id"]
    job_id = accepted["job"]["id"]
    sessions = api.app.state.sessions
    storage = api.app.state.storage
    assert processing.jobs_to_dispatch(sessions)
    processing.process_job(sessions, storage, UUID(job_id))
    processing.process_job(sessions, storage, UUID(job_id))

    document_path = f"/documents/{doc}"
    job_path = f"/jobs/{job_id}"
    job = api.get(job_path, headers=owner).json()
    assert job["status"] == "ready", job
    assert job["attempts"] == 1
    assert api.get(f"{document_path}/download", headers=owner).content == report_pdf()
    body = api.get(f"{document_path}/extraction", headers=owner).json()
    assert body["document"]["kind"] == "lab_report"
    assert body["document"]["report_date"] == "2026-01-15"
    assert body["pages"][0]["method"] == "native"
    assert len(body["results"]) == 1
    row = body["results"][0]
    assert row["page"] == 1
    assert row["extracted"]["value"] == "01.20"
    assert row["extracted"]["range_flag"] == "within"
    correction_path = f"{document_path}/results/{row['id']}"
    correction = {"version": 1, "name": "Demo analyte", "value": "2.1", "unit": "mg/dL", "reference": "1 - 2"}

    for path in (job_path, document_path, f"{document_path}/download", f"{document_path}/extraction"):
        assert api.get(path, headers=other).status_code == 404
    assert api.patch(correction_path, headers=other, json=correction).status_code == 404
    assert api.delete(document_path, headers=other).status_code == 404
    assert api.post(f"{job_path}/retry", headers=other).status_code == 404

    edited = api.patch(correction_path, headers=owner, json=correction).json()
    assert edited["correction"]["range_flag"] == "above"
    assert edited["extracted"] == row["extracted"]
    assert edited["source_text"] == row["source_text"]
    assert api.patch(correction_path, headers=owner, json=correction).status_code == 409
    assert api.delete(document_path, headers=owner).status_code == 204
    assert api.get(job_path, headers=owner).status_code == 404
    assert not storage.path(UUID(doc)).exists()
    with sessions() as db:
        assert db.get(Document, UUID(doc)) is None
        assert db.get(ProcessingJob, UUID(job_id)) is None
        assert not db.scalars(select(DocumentPage)).all()
        assert not db.scalars(select(LabResult)).all()


def test_retry_recovery_and_stale_attempt_do_not_publish(client, monkeypatch):
    api, codes = client
    owner = signup(api, codes, FIRST_EMAIL)
    accepted = upload(api, owner).json()
    identifier = accepted["job"]["id"]
    job_id = UUID(identifier)
    sessions = api.app.state.sessions
    storage = api.app.state.storage
    clock = [1_000]
    monkeypatch.setattr(processing, "time", lambda: clock[0])

    def timeout(*args):
        raise ExtractionError("extraction_timeout", retryable=True)

    monkeypatch.setattr(processing, "extract_document", timeout)
    for attempt in range(1, 4):
        assert processing.jobs_to_dispatch(sessions) == [job_id]
        assert processing.jobs_to_dispatch(sessions) == []
        processing.process_job(sessions, storage, job_id)
        clock[0] += 10 * attempt
    status = api.get(f"/jobs/{identifier}", headers=owner).json()
    assert (status["status"], status["error"], status["attempts"]) == ("failed", "extraction_timeout", 3)
    assert api.post(f"/jobs/{identifier}/retry", headers=owner).json()["status"] == "queued"
    first = processing.claim(sessions, job_id)
    assert processing.claim(sessions, job_id) is None
    clock[0] += processing.LEASE_SECONDS
    second = processing.claim(sessions, job_id)
    extraction = Extraction("lab_report", None, [Page(1, "synthetic", "native", False)], [], False)
    processing.finish(sessions, job_id, first, extraction, None)
    assert api.get(f"/jobs/{identifier}", headers=owner).json()["status"] == "processing"
    processing.finish(sessions, job_id, second, extraction, None)
    assert api.get(f"/jobs/{identifier}", headers=owner).json()["status"] == "ready"


def test_deletion_hides_data_until_storage_recovers(client, monkeypatch):
    api, codes = client
    owner = signup(api, codes, FIRST_EMAIL)
    result = upload(api, owner).json()
    doc, job_id = result["document"]["id"], result["job"]["id"]
    storage = api.app.state.storage
    sessions = api.app.state.sessions
    attempt = processing.claim(sessions, UUID(job_id))

    def unavailable(*args):
        raise OSError("file busy")

    with monkeypatch.context() as patch:
        patch.setattr(storage, "delete", unavailable)
        assert api.delete(f"/documents/{doc}", headers=owner).status_code == 202
        assert api.get(f"/documents/{doc}/download", headers=owner).status_code == 404
        assert api.get(f"/jobs/{job_id}", headers=owner).status_code == 404
        assert upload(api, owner).status_code == 409
    processing.finish(
        sessions, UUID(job_id), attempt,
        Extraction("lab_report", None, [Page(1, "synthetic", "native", False)], [], False), None,
    )
    with sessions() as db:
        assert not db.scalars(select(DocumentPage)).all()
        assert ingestion.purge_document(db, storage, UUID(doc))
    assert not storage.path(UUID(doc)).exists()
    assert upload(api, owner).status_code == 202
