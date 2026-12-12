import logging
import hashlib
import os
from pathlib import Path
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from redis import Redis
from redis.exceptions import RedisError
from sqlalchemy import event, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import sessionmaker

from .foundation import auth, conversations, records, intelligence, profiles
from .foundation.answering import LocalModel
from .foundation.database import create_database_engine
from .foundation.gemini import Gemini
from .foundation.groq import Groq
from .foundation.ollama import Ollama
from .foundation.semantic import configured_embedder
from .foundation.settings import Settings
from .foundation.storage import configured_storage


logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    logging.basicConfig(level=logging.INFO)
    settings = settings or Settings.from_env()
    engine = create_database_engine(settings.database_url, pool_pre_ping=True, hide_parameters=True)
    if engine.dialect.name == "sqlite":
        @event.listens_for(engine, "connect")
        def sqlite_foreign_keys(connection, record):
            connection.execute("PRAGMA foreign_keys=ON")
    redis = Redis.from_url(settings.redis_url, socket_timeout=2, socket_connect_timeout=2)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        runner = None
        if os.getenv("JOB_RUNNER") == "embedded":
            from .foundation.web_jobs import WebJobRunner
            runner = WebJobRunner()
            runner.start()
        try:
            yield
        finally:
            if runner:
                runner.stop()
            app.state.redis.close()
            engine.dispose()

    app = FastAPI(
        title="VitaAI API",
        lifespan=lifespan,
        telemetry={"tracing": False, "metrics": False, "logs": False, "auto_configure": False},
    )
    root=Path(__file__).resolve().parent
    files=[root/'main.py',root/'foundation/health_agent.py',root/'foundation/document_ai.py',root/'foundation/ollama.py']
    build=hashlib.sha256(''.join(hashlib.sha256(p.read_bytes()).hexdigest() for p in files).encode('ascii')).hexdigest()[:12]
    app.state.settings = settings
    app.state.assistant_model = (
        LocalModel(settings.rag_model_url) if settings.rag_answer_model or settings.rag_embedding_model else None
    )
    app.state.explainer = (
        Gemini(settings.gemini_api_key, settings.gemini_chat_model)
        if settings.ai_provider == "gemini" and (settings.gemini_synthetic_staging or settings.ai_synthetic_staging)
        and settings.gemini_api_key and settings.gemini_chat_model else None
    )
    if settings.ai_provider == "groq" and settings.ai_synthetic_staging and settings.groq_api_key:
        app.state.explainer = Groq(settings.groq_api_key, settings.groq_chat_model)
    app.state.summary_provider = None
    if settings.ai_provider == 'gemini' and app.state.explainer:
        if settings.gemini_planner_model:
            app.state.explainer.planner = Gemini(settings.gemini_api_key, settings.gemini_planner_model)
        if settings.gemini_summary_model:
            app.state.summary_provider = Gemini(settings.gemini_api_key, settings.gemini_summary_model)
    if settings.ai_provider == "ollama":
        app.state.explainer = Ollama(settings.rag_model_url, settings.ollama_chat_model,
                                     settings.ollama_model_revision)
    app.state.embedder = configured_embedder(settings.rag_model_url, settings.semantic_model,
                                             settings.semantic_model_revision)
    app.state.sessions = sessionmaker(engine)
    app.state.redis = redis
    app.state.storage = configured_storage(settings.storage_root)
    app.state.deliver_code = auth.deliver_code
    app.state.dummy_password = auth.hash_password("dummy timing comparison")

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, error: RequestValidationError):
        return JSONResponse({"detail": "Invalid request"}, status_code=422)

    @app.middleware("http")
    async def private_response_headers(request: Request, call_next):
        try:
            response = await call_next(request)
        except Exception as error:
            logger.error("Unhandled API error (%s), sqlstate=%s", type(error).__name__,
                         getattr(getattr(error,'orig',None),'pgcode',None))
            response = JSONResponse({"detail": "Internal server error"}, status_code=500)
        path = request.url.path.removeprefix(request.scope.get("root_path", ""))
        if path == "/overview" or path.startswith(("/profiles", "/auth/", "/documents", "/jobs/", "/conversations", "/health-history", "/visit-briefs", "/followups", "/episodes")):
            response.headers["Cache-Control"] = "private, no-store"
        return response

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[settings.allowed_origin],
        allow_methods=["GET", "POST", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type", "X-Profile-ID"],
    )

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/ready")
    def ready(request: Request):
        try:
            with request.app.state.sessions() as session:
                session.execute(text("SELECT 1 FROM vitaai_accounts LIMIT 1"))
            request.app.state.redis.ping()
        except (SQLAlchemyError, RedisError):
            raise HTTPException(503, "Service dependencies unavailable") from None
        return {"status": "ready"}

    @app.get("/runtime")
    def runtime():
        return {"version":"3.0", "build":build, "database":"supabase" if __import__('os').getenv('VITAAI_DB_SCHEMA') else "local",
                "storage":__import__('os').getenv('STORAGE_BACKEND','local'),
                "agent":"langgraph" if settings.agent_enabled else "legacy",
                "provider":settings.ai_provider,"model":getattr(app.state.explainer,'model',None),
                "planner_model":getattr(getattr(app.state.explainer,'planner',app.state.explainer),'model',None),
                "summary_model":getattr(app.state.summary_provider,'model',None),
                "semantic_model":getattr(app.state.embedder,'model_id',None)}

    app.include_router(profiles.router)
    app.include_router(auth.router)
    app.include_router(records.router)
    app.include_router(intelligence.router)
    app.include_router(conversations.router)
    return app
