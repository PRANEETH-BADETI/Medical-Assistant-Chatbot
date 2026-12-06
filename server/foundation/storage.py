import json
import os
import re
from contextlib import contextmanager
from datetime import datetime
from http.client import HTTPException
from pathlib import Path
from shutil import copyfileobj
from tempfile import NamedTemporaryFile, TemporaryDirectory
from typing import BinaryIO
from uuid import UUID
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

from .answering import NoRedirect


MAX_FILE_BYTES = 10 * 1024 * 1024


class LocalStorage:
    def __init__(self, root: Path):
        self.root = root
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)

    def path(self, document_id: UUID) -> Path:
        return self.root / UUID(str(document_id)).hex

    def save(self, document_id: UUID, source: BinaryIO) -> None:
        temporary = None
        try:
            with NamedTemporaryFile(dir=self.root, prefix=".upload-", delete=False) as output:
                temporary = Path(output.name)
                copyfileobj(source, output)
            os.link(temporary, self.path(document_id))
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def delete(self, document_id: UUID) -> None:
        self.path(document_id).unlink(missing_ok=True)

    @contextmanager
    def materialize(self, document_id: UUID):
        yield self.path(document_id)

    def abandoned_candidates(self, cutoff: float):
        for path in self.root.iterdir():
            try:
                if not path.is_file() or path.stat().st_mtime >= cutoff:
                    continue
                if path.name.startswith(".upload-"):
                    path.unlink(missing_ok=True)
                elif len(path.name) == 32:
                    yield UUID(hex=path.name)
            except (ValueError, OSError):
                continue


class SupabaseStorage:
    def __init__(self, url: str, bucket: str, key: str):
        if not re.fullmatch(r"https://[a-z0-9]+\.supabase\.co/?", url):
            raise ValueError("SUPABASE_URL must be a Supabase project HTTPS URL")
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,62}", bucket) or not (
            key.startswith("sb_secret_") or key.count(".") == 2
        ):
            raise ValueError("Configure a private Supabase bucket and storage key")
        self.base = url.rstrip("/") + "/storage/v1"
        self.bucket = bucket
        self.headers = {"apikey": key, "User-Agent": "VitaAI-Integration/2.0"}
        if not key.startswith("sb_secret_"):
            self.headers["Authorization"] = f"Bearer {key}"
        self.http = build_opener(ProxyHandler({}), NoRedirect)
        info = json.loads(self.request("GET", f"bucket/{self.bucket}", limit=16384))
        if info.get("public") is not False:
            raise ValueError("VitaAI requires a private Supabase bucket")

    def request(self, method: str, path: str, *, body=None, headers=None, limit=MAX_FILE_BYTES):
        request = Request(f"{self.base}/{path}", method=method, data=body,
                          headers={**self.headers, **(headers or {})})
        try:
            with self.http.open(request, timeout=15) as response:
                content = response.read(limit + 1)
        except HTTPError as exc:
            with exc:
                if exc.code == 404:
                    raise FileNotFoundError("Supabase object unavailable") from None
                if exc.code == 400 and method == "GET" and path.startswith("object/authenticated/"):
                    try:
                        status = json.loads(exc.read(16384)).get("statusCode")
                    except (ValueError, AttributeError):
                        status = None
                    if str(status) == "404":
                        raise FileNotFoundError("Supabase object unavailable") from None
            raise OSError(f"Supabase Storage request failed (HTTP {exc.code})") from None
        except HTTPException:
            raise OSError("Supabase Storage response was interrupted") from None
        if len(content) > limit:
            raise OSError("Supabase Storage response exceeded its size limit")
        return content

    def save(self, document_id: UUID, source: BinaryIO) -> None:
        content = source.read(MAX_FILE_BYTES + 1)
        if len(content) > MAX_FILE_BYTES:
            raise OSError("Original exceeded the storage size limit")
        self.request("POST", f"object/{self.bucket}/{document_id.hex}", body=content,
                     headers={"Content-Type": "application/octet-stream", "x-upsert": "false"}, limit=16384)

    def read(self, document_id: UUID) -> bytes:
        return self.request("GET", f"object/authenticated/{self.bucket}/{document_id.hex}")

    @contextmanager
    def materialize(self, document_id: UUID):
        with TemporaryDirectory(prefix="vitaai-original-") as temporary:
            path = Path(temporary) / document_id.hex
            path.write_bytes(self.read(document_id))
            yield path

    def delete(self, document_id: UUID) -> None:
        body = json.dumps({"prefixes": [document_id.hex]}).encode()
        self.request("DELETE", f"object/{self.bucket}", body=body,
                     headers={"Content-Type": "application/json"}, limit=16384)

    def abandoned_candidates(self, cutoff: float):
        candidates = []
        offset = 0
        while True:
            body = json.dumps({"prefix": "", "limit": 100, "offset": offset,
                               "sortBy": {"column": "name", "order": "asc"}}).encode()
            page = json.loads(self.request("POST", f"object/list/{self.bucket}", body=body,
                                           headers={"Content-Type": "application/json"}, limit=256 * 1024))
            for item in page:
                try:
                    if len(item["name"]) == 32 and datetime.fromisoformat(item["created_at"]).timestamp() < cutoff:
                        candidates.append(UUID(hex=item["name"]))
                except (KeyError, TypeError, ValueError):
                    continue
            if len(page) < 100:
                return candidates
            offset += len(page)


Storage = LocalStorage | SupabaseStorage


def configured_storage(root: Path) -> Storage:
    backend = os.getenv("STORAGE_BACKEND", "local")
    if backend == "local":
        return LocalStorage(root)
    if backend == "supabase":
        return SupabaseStorage(os.getenv("SUPABASE_URL", ""), os.getenv("SUPABASE_STORAGE_BUCKET", ""),
                               os.getenv("SUPABASE_STORAGE_KEY", ""))
    raise ValueError("Unsupported storage backend")
