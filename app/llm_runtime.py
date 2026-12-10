"""Cached, provider-neutral chat model construction and fallback controls."""

from __future__ import annotations

import threading
import time
from functools import lru_cache
from typing import Any

from app.llm_config import LLMConfig


_CIRCUIT_COOLDOWN_SECONDS = 30.0
_circuit_lock = threading.Lock()
_circuit_open_until: dict[str, float] = {}


def provider_model(config: LLMConfig, provider: str) -> str:
    return config.groq_model if provider == "groq" else config.gemini_model or config.model


def provider_key(config: LLMConfig, provider: str) -> str:
    if provider == "groq":
        return config.groq_api_key or (config.api_key if config.provider == "groq" else "")
    return config.gemini_api_key or (config.api_key if config.provider == "gemini" else "")


@lru_cache(maxsize=8)
def make_chat_model(config: LLMConfig, provider: str):
    """Create one LangChain chat client per immutable provider configuration."""

    key = provider_key(config, provider)
    model = provider_model(config, provider)
    if provider == "groq":
        try:
            from langchain_groq import ChatGroq
        except ImportError as exc:
            raise RuntimeError("Groq support is not installed. Install requirements.txt first.") from exc
        return ChatGroq(model=model, api_key=key, temperature=config.temperature,
                        timeout=config.api_timeout_seconds, max_retries=config.max_retries)
    try:
        from langchain_google_genai import ChatGoogleGenerativeAI
    except ImportError as exc:
        raise RuntimeError("Gemini support is not installed. Install requirements.txt first.") from exc
    return ChatGoogleGenerativeAI(model=model, google_api_key=key,
                                 temperature=config.temperature,
                                 timeout=config.api_timeout_seconds,
                                 max_retries=config.max_retries)


def provider_order(config: LLMConfig, preferred: str) -> list[str]:
    """Return available primary then at most one configured fallback."""

    providers = [preferred] if circuit_allows(preferred) else []
    fallback = config.fallback_provider
    if fallback and fallback != preferred and circuit_allows(fallback):
        providers.append(fallback)
    return providers


def circuit_allows(provider: str) -> bool:
    with _circuit_lock:
        return time.monotonic() >= _circuit_open_until.get(provider, 0.0)


def mark_provider_failure(provider: str) -> None:
    with _circuit_lock:
        _circuit_open_until[provider] = time.monotonic() + _CIRCUIT_COOLDOWN_SECONDS


def mark_provider_success(provider: str) -> None:
    with _circuit_lock:
        _circuit_open_until.pop(provider, None)


def is_transient_provider_error(exc: BaseException) -> bool:
    text = f"{type(exc).__name__} {exc}".lower()
    return any(term in text for term in (
        "429", "rate limit", "quota", "timeout", "deadlineexceeded", "readtimeout",
        "503", "service unavailable", "temporarily", "connection", "network",
    ))


def clear_provider_circuits() -> None:
    with _circuit_lock:
        _circuit_open_until.clear()
