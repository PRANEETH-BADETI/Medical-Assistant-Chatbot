"""Same-origin React + API entrypoint for single-service demo hosts."""
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from starlette.exceptions import HTTPException
from starlette.staticfiles import StaticFiles

from .main import create_app
from .foundation.settings import Settings


class SinglePageApp(StaticFiles):
    async def get_response(self, path, scope):
        try:
            return await super().get_response(path, scope)
        except HTTPException as error:
            # Unknown assets must fail; only browser navigations get the SPA.
            accepts = dict(scope.get("headers", [])).get(b"accept", b"")
            if error.status_code != 404 or scope["method"] not in ("GET", "HEAD") or b"text/html" not in accepts:
                raise
            return await super().get_response("index.html", scope)


def wrap_app(api, directory):
    @asynccontextmanager
    async def lifespan(app):
        # Mounted apps' lifespan handlers aren't invoked automatically.
        async with api.router.lifespan_context(api):
            yield

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None,
                  telemetry={"tracing": False, "metrics": False, "logs": False, "auto_configure": False})
    app.mount("/api", api)
    app.mount("/", SinglePageApp(directory=directory, html=True))
    return app


def create_hosted_app():
    settings = Settings.from_env()
    if os.getenv("RENDER"):
        if os.getenv("STORAGE_BACKEND") != "supabase":
            raise ValueError("Render requires persistent Supabase originals storage")
        if os.getenv("AI_PROVIDER") != "gemini" or os.getenv("EMBEDDING_PROVIDER") != "gemini":
            raise ValueError("Render demo requires cloud models; no local model server is installed")
        if settings.allowed_origin != os.getenv("RENDER_EXTERNAL_URL"):
            raise ValueError("CLIENT_ORIGIN must equal this service's HTTPS Render URL")
    return wrap_app(create_app(settings), Path(os.getenv("STATIC_ROOT", "/app/client/dist")))
