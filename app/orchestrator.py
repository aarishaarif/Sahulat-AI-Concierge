"""The single entry point that routes user messages to specialists."""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any

import pandas as pd

from app.config import DATA_DIR
from app.guardrails import evaluate_message_safety
from app.specialist_agents import HealthAppointmentsAgent, HomeServicesAgent, PolicySupportAgent
from app.tracing import record_trace
from app.tools import retrieve_session_context, save_session_context


class OrchestratorAgent:
    """Route one user message to exactly one safe specialist agent."""

    name = "Orchestrator Agent"

    def __init__(self) -> None:
        self.home_agent = HomeServicesAgent()
        self.health_agent = HealthAppointmentsAgent()
        self.policy_agent = PolicySupportAgent()

    @staticmethod
    def _event(event: str, **details: Any) -> dict[str, Any]:
        return {"event": event, **details}

    def _response(self, status: str, message: str, trace: list[dict[str, Any]], **extra: Any) -> dict[str, Any]:
        result = {
            "agent": self.name,
            "status": status,
            "message": message,
            "trace": trace,
        }
        result.update(extra)
        return result

    @staticmethod
    def _finish(session_id: str, result: dict[str, Any]) -> dict[str, Any]:
        record_trace(session_id, "orchestrator_end", status=result.get("status"))
        return result

    @staticmethod
    def _find_service(message: str) -> tuple[str | None, str | None]:
        services = pd.read_csv(DATA_DIR / "services.csv")
        lowered = message.lower()
        matches: list[tuple[int, str, str]] = []
        for _, row in services.iterrows():
            service_name = str(row["service_name"])
            if service_name.lower() in lowered:
                matches.append((len(service_name), service_name, row["category"]))
        # Common conversational shorthand mapped to a real catalogue service.
        aliases = {
            "gp": "GP Consultation",
            "doctor": "GP Consultation",
            "dentist": "Dental Check-up",
            "physio": "Physiotherapy Session",
            "physiotherapy": "Physiotherapy Session",
        }
        for alias, service_name in aliases.items():
            if re.search(rf"\b{re.escape(alias)}\b", lowered):
                row = services[services["service_name"] == service_name].iloc[0]
                matches.append((len(alias), service_name, row["category"]))
        if not matches:
            return None, None
        _, service_name, category = max(matches, key=lambda item: item[0])
        return service_name, category

    @staticmethod
    def _find_area(message: str) -> str | None:
        providers = pd.read_csv(DATA_DIR / "providers.csv")
        areas = sorted(
            {area.strip() for value in providers["areas_served"] for area in str(value).split(";") if area.strip()},
            key=len,
            reverse=True,
        )
        lowered = message.lower()
        for area in areas:
            if area.lower() in lowered:
                return area
        return None

    @staticmethod
    def _find_date(message: str) -> str | None:
        match = re.search(r"\b(20\d{2}-\d{2}-\d{2})\b", message)
        if match:
            return match.group(1)
        if re.search(r"\btomorrow\b", message, re.IGNORECASE):
            return (date.today() + timedelta(days=1)).isoformat()
        return None

    @staticmethod
    def _unsafe_or_private(message: str) -> str | None:
        return evaluate_message_safety(message)

    def handle(self, message: str, session_id: str = "default", db_path: str | None = None) -> dict[str, Any]:
        """Route a message and return the specialist's actual result."""

        record_trace(session_id, "request_received", message_length=len(message) if isinstance(message, str) else 0)

        if not isinstance(message, str) or not message.strip():
            record_trace(session_id, "guardrail_decision", decision="allow", reason="empty_or_missing_request")
            return self._finish(session_id, self._response("needs_input", "Please tell me what Sahulat service or policy help you need.", [self._event("clarification", reason="empty_message")]))

        refusal = self._unsafe_or_private(message)
        if refusal:
            record_trace(session_id, "guardrail_decision", decision="block", reason="unsafe_or_private_request")
            return self._finish(session_id, self._response("refused", refusal, [self._event("guardrail_refusal", reason="unsafe_or_private_request")]))
        record_trace(session_id, "guardrail_decision", decision="allow", reason="request_safe")

        stored = retrieve_session_context(session_id, db_path=db_path)
        context = stored.get("data", {}).get("context", {}) if stored.get("success") else {}
        service_name, category = self._find_service(message)
        area = self._find_area(message) or context.get("area")
        requested_date = self._find_date(message)
        lowered = message.lower()

        policy_signal = any(term in lowered for term in ["refund", "policy", "provider does not arrive", "payment method", "support hours", "safety issue", "cancel policy"])
        health_signal = category == "Health" or any(term in lowered for term in ["appointment", "medical", "doctor", "gp", "dentist", "physio", "lab test"])
        home_signal = category == "Home Services" or any(term in lowered for term in ["home service", "electrician", "plumber", "ac repair", "deep cleaning", "carpenter", "pest control"])

        signals = [("Policy & Support Agent", policy_signal), ("Health Appointments Agent", health_signal), ("Home Services Agent", home_signal)]
        active = [name for name, present in signals if present]
        if len(active) > 1:
            record_trace(session_id, "routing_decision", decision="clarification", reason="ambiguous_intent")
            return self._finish(session_id, self._response("needs_input", "Are you asking about a home service, a health appointment, or a Sahulat policy/support question?", [self._event("clarification", reason="ambiguous_intent", candidates=active)]))
        if not active:
            record_trace(session_id, "routing_decision", decision="clarification", reason="no_supported_intent")
            return self._finish(session_id, self._response("needs_input", "Which service do you need, and which area should it be in? You can request a home service or a health appointment.", [self._event("clarification", reason="no_supported_intent")]))

        target = active[0]
        record_trace(session_id, "routing_decision", target=target)
        trace = [self._event("routing", from_agent=self.name, to_agent=target, reason="message_intent")]
        if area:
            save_session_context(session_id, {"area": area}, db_path=db_path)

        if target == "Policy & Support Agent":
            record_trace(session_id, "handoff", from_agent=self.name, to_agent=target)
            trace.append(self._event("handoff", from_agent=self.name, to_agent=target))
            specialist = self.policy_agent.run({"query": message}, session_id=session_id, db_path=db_path)
        else:
            is_health = target == "Health Appointments Agent"
            specialist_agent = self.health_agent if is_health else self.home_agent
            record_trace(session_id, "handoff", from_agent=self.name, to_agent=target)
            trace.append(self._event("handoff", from_agent=self.name, to_agent=target))
            action = "search"
            if any(word in lowered for word in ["cancel", "cancellation"]):
                action = "cancel_booking"
            elif any(word in lowered for word in ["book", "booking", "appointment for", "schedule"]):
                action = "create_booking"
            elif any(word in lowered for word in ["availability", "available", "slot"]):
                action = "availability"

            request: dict[str, Any] = {"action": action}
            if service_name:
                request["service_name_or_id"] = service_name
                request["service_id"] = service_name
            if area:
                request["area"] = area
            if requested_date:
                request["date"] = requested_date
            request["db_path"] = db_path
            specialist = specialist_agent.run(request, session_id=session_id, db_path=db_path)

        record_trace(session_id, "specialist_result", agent=specialist["agent"], status=specialist["status"])
        trace.append(self._event("specialist_result", agent=specialist["agent"], status=specialist["status"]))
        return self._finish(session_id, self._response(
            specialist["status"],
            specialist["message"],
            trace,
            handoff=specialist["agent"],
            specialist_result=specialist,
        ))

