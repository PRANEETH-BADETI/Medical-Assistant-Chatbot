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
            allowed_origin=os.getenv("CLIENT_ORIGIN", "http://localhost:5173"),
            smtp_host=os.getenv("SMTP_HOST", "127.0.0.1"),
            smtp_port=int(os.getenv("SMTP_PORT", "1025")),
            mail_from=os.getenv("MAIL_FROM", "vitaai@example.test"),
            rag_model_url=os.getenv("RAG_MODEL_URL", "http://127.0.0.1:11434"),
            rag_answer_model=os.getenv("RAG_ANSWER_MODEL", ""),
            rag_embedding_model=os.getenv("RAG_EMBEDDING_MODEL", ""),
        )
