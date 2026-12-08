"""Optional live provider smoke tests.

Run with configured environment variables. This script never prints credential
values and exits successfully when a provider is not configured.
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from pydantic import BaseModel, Field

from app.llm_config import load_llm_config
from app.llm_runtime import make_chat_model, provider_model


class Greeting(BaseModel):
    answer: str = Field(description="A short answer")


def _check(provider: str, config: Any) -> None:
    key = config.groq_api_key if provider == "groq" else config.gemini_api_key
    if not key:
        print(f"{provider}: SKIPPED (API key not configured)")
        return
    started = time.perf_counter()
    try:
        model = make_chat_model(config, provider)
        basic = model.invoke("Reply with Hello only.")
        print(f"{provider}: basic=PASS {((time.perf_counter() - started) * 1000):.0f}ms")
        structured = model.with_structured_output(Greeting, method="json_schema" if provider == "groq" else "function_calling")
        result = structured.invoke("Return the answer Hello.")
        print(f"{provider}: structured={'PASS' if getattr(result, 'answer', '') else 'FAIL'}")

        def get_status(city: str) -> str:
            return f"weather tool received {city}"

        bound = model.bind_tools([get_status], tool_choice="required")
        response = bound.invoke("Use the status tool for Karachi.")
        print(f"{provider}: tool_call={'PASS' if getattr(response, 'tool_calls', []) else 'FAIL'}")
        print(f"{provider}: model={provider_model(config, provider)}")
    except Exception as exc:
        print(f"{provider}: FAIL {type(exc).__name__}: {str(exc)[:120]}")


def main() -> None:
    # load_llm_config validates only providers selected by the current mode.
    try:
        config = load_llm_config()
    except Exception as exc:
        print(f"configuration: FAIL {type(exc).__name__}: {str(exc)[:160]}")
        return
    _check("groq", config)
    _check("gemini", config)


if __name__ == "__main__":
    main()
