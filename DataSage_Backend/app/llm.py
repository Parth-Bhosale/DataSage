"""Answer generation through OpenAI, Google Gemini or Anthropic Claude.

Each provider uses its official Python SDK and the API key from config.
Model names come from <PROVIDER>_MODEL, the request, or config.DEFAULT_MODELS.
"""

from __future__ import annotations

import logging
import re
import time

from . import config

logger = logging.getLogger("datasage.llm")

MAX_OUTPUT_TOKENS = 1024
TIMEOUT_S = 60


class LLMError(RuntimeError):
    pass


def configured_providers() -> list[str]:
    return [p for p in config.LLM_PROVIDERS if config.api_key(p)]


def resolve_provider(requested: str | None) -> str | None:
    """Return the provider to use, or None for no generation (extractive answer)."""
    choice = (requested or config.default_llm_provider() or "auto").lower()
    if choice == "none":
        return None
    if choice == "auto":
        configured = configured_providers()
        return configured[0] if configured else None
    if choice not in config.LLM_PROVIDERS:
        raise LLMError(f"Unknown provider {choice!r}.")
    if not config.api_key(choice):
        raise LLMError(f"No API key is configured for {config.LLM_PROVIDERS[choice]['label']}. Add one on the Settings page.")
    return choice


# --- model lists ------------------------------------------------------------

_model_cache: dict[str, tuple[float, list[dict]]] = {}
CACHE_S = 600
_OPENAI_EXCLUDE = re.compile(r"audio|realtime|transcribe|tts|image|search|embedding|moderation|instruct|codex|dall|whisper|computer")


def list_models(provider: str, refresh: bool = False) -> list[dict]:
    """Text-generation models the key can use, newest first where the API says."""
    key = config.api_key(provider)
    if not key:
        raise LLMError(f"No API key is configured for {provider}.")
    cached = _model_cache.get(provider)
    if cached and not refresh and time.time() - cached[0] < CACHE_S and cached[1]:
        return cached[1]
    try:
        if provider == "openai":
            from openai import OpenAI

            models = [m for m in OpenAI(api_key=key, timeout=TIMEOUT_S).models.list()
                      if re.match(r"^(gpt-|o\d|chatgpt)", m.id) and not _OPENAI_EXCLUDE.search(m.id)]
            models.sort(key=lambda m: getattr(m, "created", 0) or 0, reverse=True)
            out = [{"id": m.id, "label": m.id} for m in models]
        elif provider == "anthropic":
            import anthropic

            out = [{"id": m.id, "label": getattr(m, "display_name", None) or m.id}
                   for m in anthropic.Anthropic(api_key=key, timeout=TIMEOUT_S).models.list(limit=100)]
        elif provider == "gemini":
            from google import genai

            # Keep a reference: the pager fetches lazily and a garbage-collected client closes its connection.
            client = genai.Client(api_key=key)
            out = []
            for m in client.models.list():
                actions = getattr(m, "supported_actions", None) or []
                name = (m.name or "").removeprefix("models/")
                if "generateContent" in actions and "gemini" in name and "embedding" not in name:
                    out.append({"id": name, "label": getattr(m, "display_name", None) or name})
        else:
            raise LLMError(f"Unknown provider {provider!r}.")
    except LLMError:
        raise
    except Exception as exc:
        raise LLMError(f"Could not list {provider} models: {exc}") from exc
    _model_cache[provider] = (time.time(), out)
    return out


def default_model(provider: str) -> str:
    configured = config.env(config.LLM_PROVIDERS[provider]["model_env"]) or config.DEFAULT_MODELS[provider]
    if configured:
        return configured
    # OpenAI: no stable alias, so use the newest chat model the key can see.
    models = list_models(provider)
    if not models:
        raise LLMError("No OpenAI chat models are available to this key; set OPENAI_MODEL in .env.")
    return models[0]["id"]


# --- generation -------------------------------------------------------------

def generate(provider: str, model: str | None, system: str, prompt: str) -> tuple[str, str]:
    """Return (answer_text, model_used)."""
    key = config.api_key(provider)
    if not key:
        raise LLMError(f"No API key is configured for {provider}.")
    model = (model or "").strip() or default_model(provider)
    try:
        if provider == "openai":
            from openai import OpenAI

            client = OpenAI(api_key=key, timeout=TIMEOUT_S)
            resp = client.chat.completions.create(
                model=model,
                messages=[{"role": "system", "content": system}, {"role": "user", "content": prompt}],
                max_completion_tokens=MAX_OUTPUT_TOKENS * 4,  # reasoning models spend tokens before answering
            )
            text = resp.choices[0].message.content or ""
        elif provider == "anthropic":
            import anthropic

            client = anthropic.Anthropic(api_key=key, timeout=TIMEOUT_S)
            resp = client.messages.create(
                model=model,
                max_tokens=MAX_OUTPUT_TOKENS,
                system=system,
                messages=[{"role": "user", "content": prompt}],
            )
            text = "".join(block.text for block in resp.content if getattr(block, "type", "") == "text")
        elif provider == "gemini":
            from google import genai
            from google.genai import types

            client = genai.Client(api_key=key)
            resp = client.models.generate_content(
                model=model,
                contents=prompt,
                config=types.GenerateContentConfig(system_instruction=system),
            )
            text = resp.text or ""
        else:
            raise LLMError(f"Unknown provider {provider!r}.")
    except LLMError:
        raise
    except Exception as exc:
        raise LLMError(f"{config.LLM_PROVIDERS[provider]['label']} request failed ({model}): {exc}") from exc
    text = text.strip()
    if not text:
        raise LLMError(f"{provider} returned an empty answer ({model}).")
    return text, model


def test_provider(provider: str, model: str | None = None) -> dict:
    started = time.perf_counter()
    text, used = generate(provider, model, "You are a connectivity check.", "Reply with the single word: OK")
    return {"ok": True, "model": used, "reply": text[:80], "latency_ms": round((time.perf_counter() - started) * 1000)}
