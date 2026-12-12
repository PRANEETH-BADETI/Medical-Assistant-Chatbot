import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    database_url: str
    redis_url: str
    secret_key: str
    storage_root: Path
    allowed_origin: str
    smtp_host: str
    smtp_port: int
    mail_from: str
    rag_model_url: str = "http://127.0.0.1:11434"
    rag_answer_model: str = ""
    rag_embedding_model: str = ""
    ai_provider: str = "extractive"
    agent_enabled: bool = False
    ollama_chat_model: str = "gemma3:4b"
    ollama_document_model: str = "gemma3:4b"
    ollama_model_revision: str = ""
    gemini_api_key: str = ""
    gemini_chat_model: str = ""
    gemini_planner_model: str = ""
    gemini_summary_model: str = ""
    gemini_synthetic_staging: bool = False
    ai_synthetic_staging: bool = False
    groq_api_key: str = ""
    groq_chat_model: str = "openai/gpt-oss-20b"
    semantic_model: str = ""
    semantic_model_revision: str = ""
    email_provider: str = "mailpit"
    brevo_api_key: str = ""
    brevo_from_email: str = ""
    brevo_sandbox: bool = False

    @classmethod
    def from_env(cls):
        secret = os.environ["SECRET_KEY"]
        if len(secret.encode()) < 32:
            raise ValueError("SECRET_KEY must contain at least 32 bytes")
        return cls(
            database_url=os.environ["DATABASE_URL"],
            redis_url=os.getenv("REDIS_URL", "redis://127.0.0.1:6379/0"),
            secret_key=secret,
            storage_root=Path(os.getenv("STORAGE_ROOT", "var/vitaai")),
            allowed_origin=os.getenv("CLIENT_ORIGIN", os.getenv("RENDER_EXTERNAL_URL", "http://localhost:5173")),
            smtp_host=os.getenv("SMTP_HOST", "127.0.0.1"),
            smtp_port=int(os.getenv("SMTP_PORT", "1025")),
            mail_from=os.getenv("MAIL_FROM", "vitaai@example.test"),
            rag_model_url=os.getenv("RAG_MODEL_URL", "http://127.0.0.1:11434"),
            rag_answer_model=os.getenv("RAG_ANSWER_MODEL", ""),
            rag_embedding_model=os.getenv("RAG_EMBEDDING_MODEL", ""),
            agent_enabled=os.getenv("AI_AGENT_ENABLED", "1") == "1",
            ai_provider=os.getenv("AI_PROVIDER", "extractive"),
            ollama_chat_model=os.getenv("OLLAMA_CHAT_MODEL", "gemma3:4b"),
            ollama_document_model=os.getenv("OLLAMA_DOCUMENT_MODEL", "gemma3:4b"),
            ollama_model_revision=os.getenv("OLLAMA_MODEL_REVISION", ""),
            gemini_api_key=os.getenv("GEMINI_API_KEY", ""),
            gemini_chat_model=os.getenv("GEMINI_CHAT_MODEL", ""),
            gemini_planner_model=os.getenv("GEMINI_PLANNER_MODEL", ""),
            gemini_summary_model=os.getenv("GEMINI_SUMMARY_MODEL", ""),
            gemini_synthetic_staging=os.getenv("GEMINI_SYNTHETIC_STAGING") == "1",
            ai_synthetic_staging=os.getenv("AI_SYNTHETIC_STAGING") == "1",
            groq_api_key=os.getenv("GROQ_API_KEY", ""),
            groq_chat_model=os.getenv("GROQ_CHAT_MODEL", "openai/gpt-oss-20b"),
            semantic_model=os.getenv("SEMANTIC_MODEL", ""),
            semantic_model_revision=os.getenv("SEMANTIC_MODEL_REVISION", ""),
            email_provider=os.getenv("EMAIL_PROVIDER", "mailpit"),
            brevo_api_key=os.getenv("BREVO_API_KEY", ""),
            brevo_from_email=os.getenv("BREVO_FROM_EMAIL", ""),
            brevo_sandbox=os.getenv("BREVO_SANDBOX") == "1",
        )
