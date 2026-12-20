"""Central configuration for the backend.

Two kinds of settings live here:

* **Static constants**: pipeline behaviour that is part of the product spec
  (models, thresholds, chunking, limits). Changing them is a code change, with
  tests and a PRD update, never a deploy-time toggle.
* **Environment settings**: deployment-specific values (secrets, paths, ports),
  read and validated by ``get_settings()``.

Nothing else in the backend should call ``os.getenv`` for application config.
The environment is loaded here once; modules take values from ``get_settings()``.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

# --------------------------------------------------------------------------- #
# Static constants
# --------------------------------------------------------------------------- #
COLLECTION_PREFIX = "crag_"  # per-user Chroma collection: crag_{slug}
MAX_USER_NAME_LENGTH = 64
MAX_SLUG_LENGTH = 50  # keeps collection names well inside Chroma's 63-char limit
EMBEDDING_MODEL = "text-embedding-3-small"
GRADER_MODEL = "gpt-4o-mini"
GENERATOR_MODEL = "gpt-4o"

# LLM_PROVIDER lets a deploy run on Groq's free tier instead of OpenAI for
# chat (grading, reformulation, generation) — see README "Free LLM provider".
# "openai" (default) is the PRD's spec above.
LLM_PROVIDERS = ("openai", "groq")
GROQ_GRADER_MODEL = "openai/gpt-oss-20b"
GROQ_GENERATOR_MODEL = "openai/gpt-oss-120b"
GROQ_MODEL_MAP = {GRADER_MODEL: GROQ_GRADER_MODEL, GENERATOR_MODEL: GROQ_GENERATOR_MODEL}

# EMBEDDING_PROVIDER is independent of LLM_PROVIDER. "openai" (default,
# regardless of LLM_PROVIDER) needs OPENAI_API_KEY — the lighter, safer
# choice when you have *any* OpenAI credit. Two free alternatives, for when
# you don't:
#   "local"  — a sentence-transformers model, no API key, but it pulls in a
#              CPU PyTorch build and uses real memory — on a small instance
#              (e.g. Render's free 512 MB plan) it can run the process out of
#              memory under load (confirmed: it did, on Render, under an
#              actual ingest request).
#   "gemini" — Google's hosted embeddings API (a free tier exists), needs
#              GOOGLE_API_KEY (console: aistudio.google.com/apikey). A remote
#              call like OpenAI's, so it's as lightweight as "openai" — no
#              torch, no local memory use.
# Don't switch this on a workspace that already has ingested documents — its
# stored vectors won't match a differently-embedded query.
EMBEDDING_PROVIDERS = ("openai", "local", "gemini")
LOCAL_EMBEDDING_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
GEMINI_EMBEDDING_MODEL = "models/gemini-embedding-001"

GRADE_THRESHOLD = 0.7  # a chunk passes iff score >= this
MAX_ITERATIONS = 2  # reformulation attempts before `not_found`
RETRIEVAL_TOP_K = 5

CHUNK_SIZE = 1000  # characters
CHUNK_OVERLAP = 200  # characters

LLM_TIMEOUT_SECONDS = 60
LLM_MAX_RETRIES = 2

# Input limits. Mirrored in frontend/lib/config.ts; keep the two in sync.
MAX_QUERY_LENGTH = 2_000
MAX_UPLOAD_FILES = 20
MAX_UPLOAD_BYTES = 25 * 1024 * 1024
MAX_FILENAME_LENGTH = 200
MAX_GRAPH_CACHE = 64  # compiled graphs kept in memory (one per active workspace)

MIN_API_KEY_LENGTH = 16

ENVIRONMENTS = ("development", "test", "production")
LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")


# --------------------------------------------------------------------------- #
# Environment settings
# --------------------------------------------------------------------------- #
class ConfigError(RuntimeError):
    """Raised when the environment is missing or invalid. Message lists every problem."""


@dataclass(frozen=True)
class Settings:
    environment: str
    llm_provider: str
    embedding_provider: str
    openai_api_key: str | None
    groq_api_key: str | None
    google_api_key: str | None
    backend_api_key: str | None
    chroma_persist_dir: str
    upload_dir: Path
    phoenix_port: int
    phoenix_public_url: str
    enable_observability: bool
    phoenix_collector_endpoint: str
    log_level: str

    @property
    def is_production(self) -> bool:
        return self.environment == "production"


def _env(name: str) -> str | None:
    value = os.getenv(name, "").strip()
    return value or None


def _parse_bool(name: str, default: bool, errors: list[str]) -> bool:
    raw = _env(name)
    if raw is None:
        return default
    if raw.lower() in ("1", "true", "yes", "on"):
        return True
    if raw.lower() in ("0", "false", "no", "off"):
        return False
    errors.append(f"{name} must be a boolean (true/false), got {raw!r}")
    return default


def get_settings() -> Settings:
    """Read and validate the environment. Cheap; call it where needed.

    Raises ConfigError listing *all* invalid values at once. Production-only
    requirements are enforced separately by ``validate_for_runtime``.
    """
    errors: list[str] = []

    environment = (_env("APP_ENV") or "development").lower()
    if environment not in ENVIRONMENTS:
        errors.append(f"APP_ENV must be one of {ENVIRONMENTS}, got {environment!r}")

    llm_provider = (_env("LLM_PROVIDER") or "openai").lower()
    if llm_provider not in LLM_PROVIDERS:
        errors.append(f"LLM_PROVIDER must be one of {LLM_PROVIDERS}, got {llm_provider!r}")

    embedding_provider = (_env("EMBEDDING_PROVIDER") or "openai").lower()
    if embedding_provider not in EMBEDDING_PROVIDERS:
        errors.append(f"EMBEDDING_PROVIDER must be one of {EMBEDDING_PROVIDERS}, got {embedding_provider!r}")

    port = 6006
    raw_port = _env("PHOENIX_PORT")
    if raw_port is not None:
        if raw_port.isdigit() and 1 <= int(raw_port) <= 65535:
            port = int(raw_port)
        else:
            errors.append(f"PHOENIX_PORT must be a port number (1-65535), got {raw_port!r}")

    log_level = (_env("LOG_LEVEL") or "INFO").upper()
    if log_level not in LOG_LEVELS:
        errors.append(f"LOG_LEVEL must be one of {LOG_LEVELS}, got {log_level!r}")

    enable_observability = _parse_bool("ENABLE_OBSERVABILITY", True, errors)

    if errors:
        raise ConfigError("Invalid configuration:\n  - " + "\n  - ".join(errors))

    return Settings(
        environment=environment,
        llm_provider=llm_provider,
        embedding_provider=embedding_provider,
        openai_api_key=_env("OPENAI_API_KEY"),
        groq_api_key=_env("GROQ_API_KEY"),
        google_api_key=_env("GOOGLE_API_KEY"),
        backend_api_key=_env("BACKEND_API_KEY"),
        chroma_persist_dir=_env("CHROMA_PERSIST_DIR") or "./chroma_db",
        upload_dir=Path(_env("UPLOAD_DIR") or "data/uploads"),
        phoenix_port=port,
        phoenix_public_url=(_env("PHOENIX_PUBLIC_URL") or f"http://localhost:{port}").rstrip("/"),
        enable_observability=enable_observability,
        phoenix_collector_endpoint=_env("PHOENIX_COLLECTOR_ENDPOINT") or f"http://localhost:{port}/v1/traces",
        log_level=log_level,
    )


def validate_for_runtime(settings: Settings) -> None:
    """Fail fast at startup. Production requires secrets that development can skip."""
    if not settings.is_production:
        return
    errors: list[str] = []
    if settings.llm_provider == "groq":
        if not settings.groq_api_key:
            errors.append("GROQ_API_KEY is required in production when LLM_PROVIDER=groq")
    elif not settings.openai_api_key:
        errors.append("OPENAI_API_KEY is required in production")
    if settings.embedding_provider == "openai" and not settings.openai_api_key:
        errors.append("OPENAI_API_KEY is required in production when EMBEDDING_PROVIDER=openai")
    if settings.embedding_provider == "gemini" and not settings.google_api_key:
        errors.append("GOOGLE_API_KEY is required in production when EMBEDDING_PROVIDER=gemini")
    if not settings.backend_api_key:
        errors.append("BACKEND_API_KEY is required in production")
    elif len(settings.backend_api_key) < MIN_API_KEY_LENGTH:
        errors.append(f"BACKEND_API_KEY must be at least {MIN_API_KEY_LENGTH} characters in production")
    if errors:
        raise ConfigError("Invalid configuration:\n  - " + "\n  - ".join(errors))
