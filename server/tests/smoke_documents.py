"""Exercise the real API, PostgreSQL, scheduler, worker and local extractors."""

from time import monotonic, sleep
from urllib.request import Request
from uuid import uuid4

from server.tests.document_fixtures import raster_reports, report_pdf
from server.tests.smoke_compose import API, http, request, verified_account


def upload(token, name, content_type, data):
    boundary = uuid4().hex
    headers = {"Content-Type": f"multipart/form-data; boundary={boundary}"}
    prefix = (
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{name}\"\r\n"
        f"Content-Type: {content_type}\r\n\r\n"
    ).encode()
    body = prefix + data + f"\r\n--{boundary}--\r\n".encode()
    return request(f"{API}/documents", token=token, upload=(headers, body), expected=202)


def await_job(token, url, expected_status):
    deadline = monotonic() + 75
    while monotonic() < deadline:
        job = request(url, token=token)
        if job["status"] in ("ready", "needs_review", "failed"):
            assert job["status"] == expected_status, (job["status"], job["error"])
            return job
        sleep(1)
    raise AssertionError("Processing did not reach a terminal status")


def main():
    owner = verified_account()
    other = verified_account()
    scanned, png, jpeg = raster_reports()
    native = report_pdf()
    cases = (
        ("text.pdf", "application/pdf", native, "ready", "native"),
        ("scan.pdf", "application/pdf", scanned, "needs_review", "ocr"),
        ("image.png", "image/png", png, "needs_review", "ocr"),
        ("image.jpg", "image/jpeg", jpeg, "needs_review", "ocr"),
    )
    accepted = [(upload(owner, name, mime, data), state, mode) for name, mime, data, state, mode in cases]
    duplicate = upload(owner, "alternate-name.pdf", "application/pdf", native)
    assert duplicate["job"]["id"] == accepted[0][0]["job"]["id"]

    for receipt, state, mode in accepted:
        doc = f"{API}/documents/{receipt['document']['id']}"
        job = f"{API}/jobs/{receipt['job']['id']}"
        await_job(owner, job, state)
        extraction = request(f"{doc}/extraction", token=owner)
        assert extraction["pages"][0]["method"] == mode
        assert "Laboratory" in extraction["pages"][0]["text"]
        for url in (doc, job, f"{doc}/download", f"{doc}/extraction"):
            request(url, token=other, expected=404)
        if mode == "native":
            row = extraction["results"][0]
            assert row["extracted"]["value"] == "01.20"
            assert row["extracted"]["unit"] == "mg/dL"
            assert row["page"] == 1
            authenticated_download = Request(f"{doc}/download", headers={"Authorization": f"Bearer {owner}"})
            with http.open(authenticated_download, timeout=5) as response:
                assert response.read() == native
            fields = {"version": 1, "name": "Demo analyte", "value": "2.10", "unit": "mg/dL", "reference": "1 - 2"}
            corrected = request(f"{doc}/results/{row['id']}", token=owner, payload=fields, method="PATCH")
            assert corrected["extracted"] == row["extracted"]
            assert corrected["correction"]["range_flag"] == "above"
        request(doc, token=other, method="DELETE", expected=404)
        request(doc, token=owner, method="DELETE", expected=204)
        request(job, token=owner, expected=404)
        request(f"{doc}/extraction", token=owner, expected=404)

    failed = upload(owner, "malformed.pdf", "application/pdf", b"%PDF-1.4\nsynthetic malformed document")
    job = f"{API}/jobs/{failed['job']['id']}"
    assert await_job(owner, job, "failed")["error"] == "unreadable_document"
    request(f"{job}/retry", token=other, method="POST", expected=404)
    request(f"{job}/retry", token=owner, method="POST", expected=202)
    assert await_job(owner, job, "failed")["error"] == "unreadable_document"
    request(f"{API}/documents/{failed['document']['id']}", token=owner, method="DELETE", expected=204)
    print("Document smoke passed: native PDF, scanned PDF, PNG, JPEG, review, authorization, retry and deletion.")


if __name__ == "__main__":
    main()
