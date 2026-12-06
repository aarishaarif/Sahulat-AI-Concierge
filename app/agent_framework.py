"""Small, dependency-free protocol shared by the specialist agents.

This is intentionally not an LLM simulator. Agents validate an explicit
request, call only their allow-listed tools, and expose the real tool result.
"""

from __future__ import annotations

from typing import Any, Callable

from app.tracing import record_trace


class SpecialistAgent:
    """Base protocol for a specialist with a limited tool allow-list."""

    name = "Specialist Agent"
    role = "A specialist agent"
    instructions = ""
    allowed_tools: frozenset[str] = frozenset()

    def run(self, request: dict[str, Any], session_id: str = "default", db_path: Any = None) -> dict[str, Any]:
        """Execute a specialist step with start/end and exception tracing."""

        self._trace_session_id = session_id
        record_trace(session_id, "specialist_start", agent=self.name, request_keys=sorted(request.keys()))
        try:
            result = self.handle(request)
        except Exception as exc:
            record_trace(session_id, "specialist_exception", agent=self.name, exception_type=type(exc).__name__)
            return self._base_response("failed", "The specialist encountered an internal error.", error="specialist_exception")
        record_trace(session_id, "specialist_end", agent=self.name, status=result.get("status"), tool_call_count=len(result.get("tool_calls", [])))
        return result

    def _base_response(self, status: str, message: str, **extra: Any) -> dict[str, Any]:
        response = {
            "agent": self.name,
            "role": self.role,
            "status": status,
            "message": message,
            "tool_calls": [],
        }
        response.update(extra)
        return response

    def _call_tool(self, tool_name: str, tool: Callable[..., dict[str, Any]], **arguments: Any) -> dict[str, Any]:
        """Call an allow-listed tool and return an inspectable trace record."""

        if tool_name not in self.allowed_tools:
            raise PermissionError(f"{self.name} cannot call tool '{tool_name}'")
        arguments["_trace_session_id"] = getattr(self, "_trace_session_id", "default")
        result = tool(**arguments)
        self._last_tool_call = {
            "tool": tool_name,
            "success": bool(result.get("success")),
            "message": result.get("message", ""),
        }
        return result

    def _finish_tool_result(self, result: dict[str, Any]) -> dict[str, Any]:
        trace = [getattr(self, "_last_tool_call", {"tool": "unknown", "success": False})]
        if result.get("success"):
            return self._base_response(
                "completed",
                result["message"],
                data=result.get("data", {}),
                tool_calls=trace,
            )
        return self._base_response(
            "failed",
            result["message"],
            error=result.get("error", "tool_error"),
            data=result.get("data", {}),
            tool_calls=trace,
        )

