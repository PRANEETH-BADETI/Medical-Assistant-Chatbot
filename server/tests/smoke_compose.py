"""Verify the real loopback API and Mailpit using a new synthetic account."""

import json
import os
import re
import secrets
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import ProxyHandler, Request, build_opener
from uuid import uuid4


API = os.getenv("VITAAI_SMOKE_API", "http://127.0.0.1:8000")
INBOX = os.getenv("VITAAI_SMOKE_INBOX", "http://127.0.0.1:8025")
http = build_opener(ProxyHandler({}))


def request(url, *, payload=None, form=None, token=None, expected=200, method=None, upload=None):
    headers, body = upload if upload is not None else ({}, None)
    if payload is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(payload).encode()
    if form is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded"
        body = urlencode(form).encode()
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    try:
        response = http.open(Request(url, data=body, headers=headers, method=method), timeout=10)
    except HTTPError as error:
        response = error
    with response:
        assert response.status == expected, f"{url.split('?')[0]} returned {response.status}, expected {expected}"
        data = response.read()
    return json.loads(data) if data else None


def verified_account():
    email = f"smoke-{uuid4().hex}@example.com"
    password = secrets.token_urlsafe(24)
    signup = {"email": email, "password": password}
    request(f"{API}/auth/register", payload=signup, expected=202)
    request(f"{API}/auth/register", payload=signup, expected=429)
    request(f"{API}/auth/login", form={"username": email, "password": password}, expected=401)

    messages = request(f"{INBOX}/api/v1/messages")["messages"]
    message_id = next(
        message["ID"] for message in messages
        if any(recipient["Address"] == email for recipient in message["To"])
    )
    message = request(f"{INBOX}/api/v1/message/{message_id}")
    code = re.search(r"\b[0-9]{6}\b", message["Text"]).group()
    request(f"{API}/auth/verify", payload={"email": email, "otp": code}, expected=204)
    token = request(f"{API}/auth/login", form={"username": email, "password": password})["access_token"]
    assert request(f"{API}/auth/me", token=token)["email"] == email
    return token


def main():
    assert request(f"{API}/health") == {"status": "ok"}
    assert request(f"{API}/ready") == {"status": "ready"}
    token = verified_account()
    assert request(f"{API}/documents", token=token) == []
    request(f"{API}/jobs/{uuid4()}", expected=401)
    print("Compose smoke passed: health, readiness, throttling, SMTP verification, login and access control.")


if __name__ == "__main__":
    main()
