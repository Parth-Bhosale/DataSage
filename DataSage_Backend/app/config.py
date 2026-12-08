"""Settings loaded from the backend .env file.

API keys live only on the server: in .env, or entered on the Settings page,
which keeps them in memory and (by default) writes them back to .env.
They are never sent to the browser; the API only reports whether a key is set.
"""

from __future__ import annotations

import os
import threading
from pathlib import Path

from dotenv import load_dotenv, set_key, unset_key

BACKEND_DIR = Path(__file__).resolve().parent.parent
ENV_FILE = BACKEND_DIR / ".env"
load_dotenv(ENV_FILE)

# The schema declares document_chunk.embedding as vector(384).
EMBEDDING_DIM = 384

LLM_PROVIDERS = {
    "openai": {"label": "OpenAI", "key_env": "OPENAI_API_KEY", "model_env": "OPENAI_MODEL"},
    "gemini": {"label": "Google Gemini", "key_env": "GEMINI_API_KEY", "model_env": "GEMINI_MODEL"},
    "anthropic": {"label": "Anthropic Claude", "key_env": "ANTHROPIC_API_KEY", "model_env": "ANTHROPIC_MODEL"},
}

# Defaults used when no *_MODEL variable is set. OpenAI has no stable
# "latest" alias, so an empty default means "pick the newest GPT chat model
# from the account's model list" (see llm.default_model).
DEFAULT_MODELS = {
    "openai": "",
    "gemini": "gemini-flash-latest",
    "anthropic": "claude-sonnet-5-5",
}

EMBEDDING_PROVIDERS = {
    "local": {"label": "Local (fastembed, no API key)", "model": "BAAI/bge-small-en-v1.5"},
    "openai": {"label": "OpenAI", "model": "text-embedding-3-small"},
    "gemini": {"label": "Google Gemini", "model": "gemini-embedding-001"},
}

_lock = threading.Lock()


def env(name: str, default: str = "") -> str:
    return os.getenv(name, default).strip()


def db_params() -> dict:
    return {
        "host": env("DB_HOST", "127.0.0.1"),
        "port": int(env("DB_PORT", "5432")),
        "dbname": env("DB_NAME", "datasage"),
        "user": env("DB_USER", "postgres"),
        "password": os.getenv("DB_PASSWORD", ""),
    }


def demo_user_id() -> int:
    return int(env("DEMO_USER_ID", "1"))


def cors_origins() -> list[str]:
    raw = env("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
    return [o.strip() for o in raw.split(",") if o.strip()]


def api_key(provider: str) -> str:
    if provider == "gemini":
        return env("GEMINI_API_KEY") or env("GOOGLE_API_KEY")
    return env(LLM_PROVIDERS[provider]["key_env"])


def set_setting(name: str, value: str | None, persist: bool) -> None:
    """Update a setting in this process and optionally in the .env file."""
    with _lock:
        if value:
            os.environ[name] = value
        else:
            os.environ.pop(name, None)
        if persist:
            ENV_FILE.touch(exist_ok=True)
            if value:
                set_key(str(ENV_FILE), name, value, quote_mode="never")
            else:
                unset_key(str(ENV_FILE), name, quote_mode="never")


def embedding_provider() -> str:
    provider = env("EMBEDDING_PROVIDER", "local").lower()
    return provider if provider in EMBEDDING_PROVIDERS else "local"


def embedding_model() -> str:
    provider = embedding_provider()
    return env("EMBEDDING_MODEL") or EMBEDDING_PROVIDERS[provider]["model"]


def embedding_tag() -> str:
    """Identifies the model behind the stored vectors, e.g. 'local:BAAI/bge-small-en-v1.5'."""
    return f"{embedding_provider()}:{embedding_model()}"


def default_llm_provider() -> str:
    """'auto' picks the first provider with a key; 'none' disables generation."""
    return env("LLM_PROVIDER", "auto").lower()


def auto_reembed() -> bool:
    return env("AUTO_REEMBED", "true").lower() in {"1", "true", "yes"}
