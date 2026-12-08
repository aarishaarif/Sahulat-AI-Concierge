"""Structured, redacted application tracing for the Sahulat demo."""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
import uuid
from datetime import datetime, timezone
from functools import wraps
from pathlib import Path
from typing import Any, Callable

from app.config import PROJECT_ROOT


TRACE_PATH = PROJECT_ROOT / "logs" / "sahulat_trace.jsonl"
_WRITE_LOCK = threading.Lock()
_SENSITIVE_KEYS = {"text", "message_text", "query", "prompt", "email", "phone", "name", "address", "credential", "password", "token", "secret"}


def _session_ref(session_id: Any) -> str:
    return hashlib.sha256(str(session_id).encode("utf-8")).hexdigest()[:12]


def _safe_value(key: str, value: Any) -> Any:
    lowered = key.lower()
    if any(term in lowered for term in _SENSITIVE_KEYS):
        return "[REDACTED]"
    if isinstance(value, dict):
        return {str(child_key): _safe_value(str(child_key), child_value) for child_key, child_value in value.items()}
    if isinstance(value, list):
        return [_safe_value(key, child) for child in value]
    if isinstance(value, str) and ("@" in value or len(value) > 160):
        return "[REDACTED]"
    return value


def record_trace(session_id: Any, event: str, **details: Any) -> dict[str, Any]:
    """Append one safe JSON event; tracing failures never break the app."""

    record = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "event_id": uuid.uuid4().hex[:16],
        "session_ref": _session_ref(session_id),
        "event": event,
        "details": {key: _safe_value(key, value) for key, value in details.items()},
    }
    try:
        path_value = os.getenv("SAHULAT_TRACE_LOG")
        path = Path(path_value) if path_value else TRACE_PATH
        path.parent.mkdir(parents=True, exist_ok=True)
        with _WRITE_LOCK:
            with path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, ensure_ascii=True) + "\n")
    except OSError:
        pass
    return record


def read_trace_events(limit: int = 100) -> list[dict[str, Any]]:
    """Read recent structured events for the demo panel."""

    path_value = os.getenv("SAHULAT_TRACE_LOG")
    path = Path(path_value) if path_value else TRACE_PATH
    if not path.is_file():
        return []
    try:
        lines = path.read_text(encoding="utf-8").splitlines()[-max(1, limit):]
        return [json.loads(line) for line in lines if line.strip()]
    except (OSError, json.JSONDecodeError):
        return []


def traced_tool(tool_name: str) -> Callable:
    """Decorate a tool with invocation, result, and exception events."""

    def decorator(function: Callable) -> Callable:
        @wraps(function)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            trace_session_id = kwargs.pop("_trace_session_id", None)
            session_id = trace_session_id or kwargs.get("session_id", "default")
            record_trace(session_id, "tool_invocation", tool=tool_name, argument_keys=sorted(kwargs.keys()))
            started = time.perf_counter()
            try:
                result = function(*args, **kwargs)
            except Exception as exc:
                record_trace(session_id, "tool_exception", tool=tool_name, exception_type=type(exc).__name__)
                raise
            record_trace(
                session_id,
                "tool_result",
                tool=tool_name,
                success=bool(result.get("success")) if isinstance(result, dict) else False,
                error=result.get("error") if isinstance(result, dict) and not result.get("success") else None,
                duration_ms=round((time.perf_counter() - started) * 1000, 2),
            )
            return result

        return wrapper

    return decorator

