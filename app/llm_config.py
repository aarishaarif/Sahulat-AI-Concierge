"""Provider-neutral configuration for the Sahulat LLM runtime."""

from __future__ import annotations

import os
from dataclasses import dataclass


class LLMConfigurationError(RuntimeError):
    """Raised when the selected LLM runtime is not configured or invalid."""


@dataclass(frozen=True)
class LLMConfig:
    # Legacy fields remain first so existing GeminiConfig callers stay compatible.
    api_key: str
    model: str
    temperature: float = 0.0
    max_tool_rounds: int = 2
    api_timeout_seconds: float = 25.0
    overall_timeout_seconds: float = 45.0
    max_retries: int = 0
    provider: str = "gemini"
    intent_provider: str = "gemini"
    chat_provider: str = "gemini"
    specialist_provider: str = "gemini"
    fallback_provider: str | None = None
    groq_api_key: str = ""
    groq_model: str = "openai/gpt-oss-20b"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"


# Backward-compatible public name used by the existing code and tests.
GeminiConfig = LLMConfig
_PROVIDERS = {"groq", "gemini"}


def _load_dotenv() -> None:
    try:
        from dotenv import load_dotenv
        load_dotenv()
    except ImportError:
        pass


def _provider_value(name: str, default: str) -> str:
    value = os.getenv(name, default).strip().lower()
    if value not in _PROVIDERS:
        raise LLMConfigurationError(f"{name} must be one of: groq, gemini.")
    return value


def _numeric_settings() -> tuple[float, int, float, float, int]:
    try:
        temperature = float(os.getenv("GEMINI_TEMPERATURE", "0"))
        rounds = int(os.getenv("LLM_MAX_TOOL_ROUNDS", os.getenv("GEMINI_MAX_TOOL_ROUNDS", "2")))
        timeout = float(os.getenv("LLM_TIMEOUT_SECONDS", os.getenv("GEMINI_API_TIMEOUT_SECONDS", "25")))
        overall = float(os.getenv("LLM_OVERALL_TIMEOUT_SECONDS", os.getenv("GEMINI_OVERALL_TIMEOUT_SECONDS", "45")))
        retries = int(os.getenv("LLM_MAX_RETRIES", os.getenv("GEMINI_MAX_RETRIES", "0")))
    except ValueError as exc:
        raise LLMConfigurationError("LLM temperature, timeout, retry, and tool-round settings must be numeric.") from exc
    if not 0 <= temperature <= 2:
        raise LLMConfigurationError("GEMINI_TEMPERATURE must be between 0 and 2.")
    if not 1 <= rounds <= 8:
        raise LLMConfigurationError("LLM_MAX_TOOL_ROUNDS must be between 1 and 8.")
    if not 1 <= timeout <= 120 or not 1 <= overall <= 300:
        raise LLMConfigurationError("LLM timeouts are outside the supported range.")
    if retries < 0 or retries > 2:
        raise LLMConfigurationError("LLM_MAX_RETRIES must be between 0 and 2.")
    return temperature, rounds, timeout, overall, retries


def load_llm_config() -> LLMConfig:
    """Load validated Groq-only, Gemini-only, or hybrid configuration."""

    _load_dotenv()
    mode = os.getenv("LLM_PROVIDER", "groq").strip().lower()
    if mode not in {"groq", "gemini", "hybrid"}:
        raise LLMConfigurationError("LLM_PROVIDER must be groq, gemini, or hybrid.")
    default_provider = "groq" if mode == "hybrid" else mode
    intent = _provider_value("INTENT_PROVIDER", default_provider)
    chat = _provider_value("CHAT_PROVIDER", default_provider)
    specialist = _provider_value("SPECIALIST_PROVIDER", default_provider)
    fallback_raw = os.getenv("FALLBACK_PROVIDER", "").strip().lower()
    if fallback_raw and fallback_raw not in _PROVIDERS:
        raise LLMConfigurationError("FALLBACK_PROVIDER must be empty, groq, or gemini.")
    fallback = fallback_raw or None
    groq_key = os.getenv("GROQ_API_KEY", "").strip()
    gemini_key = os.getenv("GOOGLE_API_KEY", "").strip()
    required = {intent, chat, specialist} | ({fallback} if fallback else set())
    missing = []
    if "groq" in required and not groq_key:
        missing.append("GROQ_API_KEY")
    if "gemini" in required and not gemini_key:
        missing.append("GOOGLE_API_KEY")
    if missing:
        raise LLMConfigurationError(f"Selected LLM provider is not configured: {', '.join(missing)}. Add it to .env or Streamlit Secrets.")
    temperature, rounds, timeout, overall, retries = _numeric_settings()
    groq_model = os.getenv("GROQ_MODEL", "openai/gpt-oss-20b").strip()
    gemini_model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()
    if not groq_model or not gemini_model:
        raise LLMConfigurationError("GROQ_MODEL and GEMINI_MODEL must not be empty.")
    selected = intent
    return LLMConfig(
        api_key=groq_key if selected == "groq" else gemini_key,
        model=groq_model if selected == "groq" else gemini_model,
        temperature=temperature, max_tool_rounds=rounds,
        api_timeout_seconds=timeout, overall_timeout_seconds=overall,
        max_retries=retries, provider=mode, intent_provider=intent,
        chat_provider=chat, specialist_provider=specialist,
        fallback_provider=fallback, groq_api_key=groq_key, groq_model=groq_model,
        gemini_api_key=gemini_key, gemini_model=gemini_model,
    )


def load_gemini_config() -> LLMConfig:
    """Backward-compatible Gemini-only loader."""

    _load_dotenv()
    key = os.getenv("GOOGLE_API_KEY", "").strip()
    if not key:
        raise LLMConfigurationError("GOOGLE_API_KEY is not configured. Add it to .env or Streamlit Secrets.")
    temperature, rounds, timeout, overall, retries = _numeric_settings()
    model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()
    if not model:
        raise LLMConfigurationError("GEMINI_MODEL must not be empty.")
    return LLMConfig(api_key=key, model=model, temperature=temperature, max_tool_rounds=rounds,
                     api_timeout_seconds=timeout, overall_timeout_seconds=overall,
                     max_retries=retries, provider="gemini", intent_provider="gemini",
                     chat_provider="gemini", specialist_provider="gemini",
                     gemini_api_key=key, gemini_model=model)
