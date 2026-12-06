"""Configuration for the explicit Gemini/LangGraph runtime."""

from __future__ import annotations

import os
from dataclasses import dataclass


class LLMConfigurationError(RuntimeError):
    """Raised when the LLM runtime is not configured or is invalid."""


@dataclass(frozen=True)
class GeminiConfig:
    api_key: str
    model: str
    temperature: float = 0.0
    max_tool_rounds: int = 4


def load_gemini_config() -> GeminiConfig:
    try:
        from dotenv import load_dotenv
        load_dotenv()
    except ImportError:
        # Environment variables supplied by the process remain supported even
        # when optional .env loading is unavailable.
        pass
    api_key = os.getenv("GOOGLE_API_KEY", "").strip()
    if not api_key:
        raise LLMConfigurationError(
            "GOOGLE_API_KEY is not configured. Copy .env.example to .env and add your Gemini API key."
        )
    model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()
    if not model:
        raise LLMConfigurationError("GEMINI_MODEL must not be empty.")
    try:
        temperature = float(os.getenv("GEMINI_TEMPERATURE", "0"))
        max_tool_rounds = int(os.getenv("GEMINI_MAX_TOOL_ROUNDS", "4"))
    except ValueError as exc:
        raise LLMConfigurationError("Gemini temperature and tool-round settings must be numeric.") from exc
    if temperature < 0 or temperature > 2:
        raise LLMConfigurationError("GEMINI_TEMPERATURE must be between 0 and 2.")
    if max_tool_rounds < 1 or max_tool_rounds > 8:
        raise LLMConfigurationError("GEMINI_MAX_TOOL_ROUNDS must be between 1 and 8.")
    return GeminiConfig(api_key=api_key, model=model, temperature=temperature, max_tool_rounds=max_tool_rounds)

