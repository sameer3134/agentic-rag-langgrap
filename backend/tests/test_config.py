"""Settings parsing and production validation."""
from __future__ import annotations

from pathlib import Path

import pytest

import config
from config import ConfigError, get_settings, validate_for_runtime

ENV_NAMES = (
    "APP_ENV", "LLM_PROVIDER", "EMBEDDING_PROVIDER", "OPENAI_API_KEY", "GROQ_API_KEY", "GOOGLE_API_KEY",
    "BACKEND_API_KEY", "CHROMA_PERSIST_DIR", "UPLOAD_DIR", "PHOENIX_PORT", "PHOENIX_PUBLIC_URL",
    "PHOENIX_COLLECTOR_ENDPOINT", "ENABLE_OBSERVABILITY", "LOG_LEVEL",
)


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    for name in ENV_NAMES:
        monkeypatch.delenv(name, raising=False)


def test_defaults():
    s = get_settings()
    assert s.environment == "development" and not s.is_production
    assert s.chroma_persist_dir == "./chroma_db"
    assert s.upload_dir == Path("data/uploads")
    assert s.phoenix_port == 6006
    assert s.phoenix_public_url == "http://localhost:6006"
    assert s.phoenix_collector_endpoint == "http://localhost:6006/v1/traces"
    assert s.enable_observability is True
    assert s.log_level == "INFO"
    assert s.llm_provider == "openai"
    assert s.embedding_provider == "openai"
    assert s.openai_api_key is None and s.groq_api_key is None and s.google_api_key is None
    assert s.backend_api_key is None


def test_reads_environment(monkeypatch):
    monkeypatch.setenv("APP_ENV", "Production")
    monkeypatch.setenv("OPENAI_API_KEY", " sk-x ")
    monkeypatch.setenv("CHROMA_PERSIST_DIR", "/data/chroma")
    monkeypatch.setenv("UPLOAD_DIR", "/data/up")
    monkeypatch.setenv("PHOENIX_PORT", "7000")
    monkeypatch.setenv("LOG_LEVEL", "debug")
    monkeypatch.setenv("ENABLE_OBSERVABILITY", "off")
    monkeypatch.setenv("PHOENIX_COLLECTOR_ENDPOINT", "http://phoenix:6006/v1/traces")
    monkeypatch.setenv("LLM_PROVIDER", "GROQ")
    monkeypatch.setenv("GROQ_API_KEY", " gsk-x ")
    monkeypatch.setenv("EMBEDDING_PROVIDER", "LOCAL")
    s = get_settings()
    assert s.phoenix_collector_endpoint == "http://phoenix:6006/v1/traces"
    assert s.is_production
    assert s.openai_api_key == "sk-x"
    assert s.llm_provider == "groq"
    assert s.groq_api_key == "gsk-x"
    assert s.embedding_provider == "local"
    assert s.chroma_persist_dir == "/data/chroma"
    assert s.upload_dir == Path("/data/up")
    assert s.phoenix_port == 7000 and s.phoenix_public_url == "http://localhost:7000"
    assert s.log_level == "DEBUG"
    assert s.enable_observability is False


@pytest.mark.parametrize("value", ["1", "true", "YES", "on"])
def test_bool_true_values(monkeypatch, value):
    monkeypatch.setenv("ENABLE_OBSERVABILITY", value)
    assert get_settings().enable_observability is True


def test_blank_values_are_treated_as_unset(monkeypatch):
    monkeypatch.setenv("PHOENIX_PORT", "  ")
    monkeypatch.setenv("BACKEND_API_KEY", "")
    s = get_settings()
    assert s.phoenix_port == 6006 and s.backend_api_key is None


def test_reports_every_invalid_value_at_once(monkeypatch):
    monkeypatch.setenv("APP_ENV", "staging")
    monkeypatch.setenv("PHOENIX_PORT", "99999")
    monkeypatch.setenv("LOG_LEVEL", "LOUD")
    monkeypatch.setenv("ENABLE_OBSERVABILITY", "maybe")
    with pytest.raises(ConfigError) as exc:
        get_settings()
    message = str(exc.value)
    for fragment in ("APP_ENV", "PHOENIX_PORT", "LOG_LEVEL", "ENABLE_OBSERVABILITY"):
        assert fragment in message


def test_non_numeric_port_rejected(monkeypatch):
    monkeypatch.setenv("PHOENIX_PORT", "abc")
    with pytest.raises(ConfigError, match="PHOENIX_PORT"):
        get_settings()


def test_invalid_llm_provider_rejected(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "anthropic")
    with pytest.raises(ConfigError, match="LLM_PROVIDER"):
        get_settings()


def test_llm_provider_is_case_insensitive(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "Groq")
    assert get_settings().llm_provider == "groq"


def test_invalid_embedding_provider_rejected(monkeypatch):
    monkeypatch.setenv("EMBEDDING_PROVIDER", "cohere")
    with pytest.raises(ConfigError, match="EMBEDDING_PROVIDER"):
        get_settings()


def test_embedding_provider_is_case_insensitive(monkeypatch):
    monkeypatch.setenv("EMBEDDING_PROVIDER", "Local")
    assert get_settings().embedding_provider == "local"


def test_development_does_not_require_secrets():
    validate_for_runtime(get_settings())  # no raise


def test_production_requires_both_secrets(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    with pytest.raises(ConfigError) as exc:
        validate_for_runtime(get_settings())
    assert "OPENAI_API_KEY is required" in str(exc.value)
    assert "BACKEND_API_KEY is required" in str(exc.value)


def test_production_rejects_short_api_key(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-x")
    monkeypatch.setenv("BACKEND_API_KEY", "short")
    with pytest.raises(ConfigError, match="at least 16 characters"):
        validate_for_runtime(get_settings())


def test_production_accepts_valid_config(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-x")
    monkeypatch.setenv("BACKEND_API_KEY", "k" * config.MIN_API_KEY_LENGTH)
    validate_for_runtime(get_settings())


def test_production_with_groq_provider_requires_groq_key_not_openai(monkeypatch):
    # EMBEDDING_PROVIDER defaults to "openai" regardless of LLM_PROVIDER, so this
    # also needs OPENAI_API_KEY unless EMBEDDING_PROVIDER=local is set too.
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.setenv("EMBEDDING_PROVIDER", "local")
    monkeypatch.setenv("BACKEND_API_KEY", "k" * config.MIN_API_KEY_LENGTH)
    with pytest.raises(ConfigError) as exc:
        validate_for_runtime(get_settings())
    assert "GROQ_API_KEY is required" in str(exc.value)
    assert "OPENAI_API_KEY" not in str(exc.value)


def test_production_with_groq_provider_and_key_passes_without_openai_key(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.setenv("EMBEDDING_PROVIDER", "local")
    monkeypatch.setenv("GROQ_API_KEY", "gsk-x")
    monkeypatch.setenv("BACKEND_API_KEY", "k" * config.MIN_API_KEY_LENGTH)
    validate_for_runtime(get_settings())  # no raise, no OPENAI_API_KEY needed


def test_production_groq_chat_with_default_embedding_provider_still_needs_openai_key(monkeypatch):
    """The hybrid (and default) setup: Groq chat, OpenAI embeddings. Fixes the
    real failure mode this guards against: local embeddings OOM'd a 512 MB
    Render instance under an actual ingest request."""
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "gsk-x")
    monkeypatch.setenv("BACKEND_API_KEY", "k" * config.MIN_API_KEY_LENGTH)
    with pytest.raises(ConfigError, match="OPENAI_API_KEY is required in production when EMBEDDING_PROVIDER=openai"):
        validate_for_runtime(get_settings())


def test_production_groq_chat_with_openai_embeddings_passes(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "gsk-x")
    monkeypatch.setenv("OPENAI_API_KEY", "sk-x")
    monkeypatch.setenv("BACKEND_API_KEY", "k" * config.MIN_API_KEY_LENGTH)
    validate_for_runtime(get_settings())  # no raise


def test_production_gemini_embeddings_requires_google_key(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "gsk-x")
    monkeypatch.setenv("EMBEDDING_PROVIDER", "gemini")
    monkeypatch.setenv("BACKEND_API_KEY", "k" * config.MIN_API_KEY_LENGTH)
    with pytest.raises(ConfigError, match="GOOGLE_API_KEY is required in production when EMBEDDING_PROVIDER=gemini"):
        validate_for_runtime(get_settings())


def test_production_groq_chat_with_gemini_embeddings_passes_with_no_openai_key(monkeypatch):
    """The fully OpenAI-free deploy: Groq chat, Gemini embeddings, no OPENAI_API_KEY at all."""
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "gsk-x")
    monkeypatch.setenv("EMBEDDING_PROVIDER", "gemini")
    monkeypatch.setenv("GOOGLE_API_KEY", "AIza-x")
    monkeypatch.setenv("BACKEND_API_KEY", "k" * config.MIN_API_KEY_LENGTH)
    validate_for_runtime(get_settings())  # no raise, no OPENAI_API_KEY needed


def test_static_constants_match_the_spec():
    """Guards the PRD-defined behaviour against accidental edits."""
    assert config.GRADE_THRESHOLD == 0.7
    assert config.MAX_ITERATIONS == 2
    assert config.RETRIEVAL_TOP_K == 5
    assert (config.CHUNK_SIZE, config.CHUNK_OVERLAP) == (1000, 200)
    assert config.GRADER_MODEL == "gpt-4o-mini" and config.GENERATOR_MODEL == "gpt-4o"
    assert config.EMBEDDING_MODEL == "text-embedding-3-small"
    assert config.LLM_PROVIDERS == ("openai", "groq")
    assert config.EMBEDDING_PROVIDERS == ("openai", "local", "gemini")
    assert config.GEMINI_EMBEDDING_MODEL == "models/gemini-embedding-001"
    assert config.GROQ_MODEL_MAP == {
        "gpt-4o-mini": "openai/gpt-oss-20b",
        "gpt-4o": "openai/gpt-oss-120b",
    }
    assert config.COLLECTION_PREFIX == "crag_"
    assert config.MAX_USER_NAME_LENGTH == 64
