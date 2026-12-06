"""The three tool-backed Sahulat specialist agents.

Requests are dictionaries so the future orchestrator can provide explicit
intent and fields without asking an LLM to guess sensitive action details.
"""

from __future__ import annotations

from typing import Any

import pandas as pd

from app.agent_framework import SpecialistAgent
from app.config import DATA_DIR
from app.tools import (
    cancel_booking,
    check_availability,
    create_booking,
    retrieve_policy,
    search_providers,
)


def _missing(request: dict[str, Any], fields: list[str]) -> list[str]:
    return [field for field in fields if request.get(field) in (None, "")]


def _needs_fields(agent: SpecialistAgent, fields: list[str]) -> dict[str, Any]:
    return agent._base_response(
        "needs_input",
        "Please provide the missing details before I use a tool.",
        missing_fields=fields,
    )


def _confirmation(agent: SpecialistAgent, action: str) -> dict[str, Any]:
    return agent._base_response(
        "confirmation_required",
        f"Please explicitly confirm that you want to {action}.",
        confirmation_required=True,
    )


class HomeServicesAgent(SpecialistAgent):
    name = "Home Services Agent"
    role = "Finds and manages home-service providers and bookings."
    instructions = (
        "Use only home-service provider, availability, booking, and cancellation tools. "
        "Collect missing fields and require explicit confirmation for state-changing actions."
    )
    allowed_tools = frozenset({"search_providers", "check_availability", "create_booking", "cancel_booking"})

    def handle(self, request: dict[str, Any]) -> dict[str, Any]:
        action = request.get("action")
        if action == "search":
            fields = _missing(request, ["service_name_or_id", "area"])
            if fields:
                return _needs_fields(self, fields)
            service = pd.read_csv(DATA_DIR / "services.csv")
            matches = service[
                (service["service_id"].str.lower() == str(request["service_name_or_id"]).strip().lower())
                | (service["service_name"].str.lower() == str(request["service_name_or_id"]).strip().lower())
            ]
            if matches.empty or matches.iloc[0]["category"] != "Home Services":
                return self._base_response("failed", "That is not a home service in the clean catalogue.", error="not_home_service")
            result = self._call_tool("search_providers", search_providers, service_name_or_id=request["service_name_or_id"], area=request["area"])
            return self._finish_tool_result(result)

        if action == "availability":
            fields = _missing(request, ["provider_id", "date"])
            if fields:
                return _needs_fields(self, fields)
            result = self._call_tool("check_availability", check_availability, provider_id=request["provider_id"], date=request["date"])
            return self._finish_tool_result(result)

        if action == "create_booking":
            fields = _missing(request, ["customer_id", "provider_id", "service_id", "date", "slot", "area", "quoted_price_pkr"])
            if fields:
                return _needs_fields(self, fields)
            if request.get("confirmed") is not True:
                return _confirmation(self, "create this home-service booking")
            booking_args = {key: request[key] for key in ["customer_id", "provider_id", "service_id", "date", "slot", "area", "quoted_price_pkr", "confirmed"]}
            booking_args.update({key: request[key] for key in ["session_id", "confirmation_id"] if key in request})
            booking_args["db_path"] = request.get("db_path")
            result = self._call_tool("create_booking", create_booking, **booking_args)
            return self._finish_tool_result(result)

        if action == "cancel_booking":
            fields = _missing(request, ["booking_id", "customer_id"])
            if fields:
                return _needs_fields(self, fields)
            if request.get("confirmed") is not True:
                return _confirmation(self, "cancel this home-service booking")
            cancellation_args = {"booking_id": request["booking_id"], "customer_id": request["customer_id"], "confirmed": request["confirmed"], "db_path": request.get("db_path")}
            cancellation_args.update({key: request[key] for key in ["session_id", "confirmation_id"] if key in request})
            result = self._call_tool("cancel_booking", cancel_booking, **cancellation_args)
            return self._finish_tool_result(result)

        return self._base_response("needs_input", "Choose search, availability, create_booking, or cancel_booking.", missing_fields=["action"])


class HealthAppointmentsAgent(SpecialistAgent):
    name = "Health Appointments Agent"
    role = "Finds and manages health-service providers and appointments."
    instructions = (
        "Use only health providers, availability, booking, and cancellation tools. "
        "Do not diagnose or replace a medical professional. Require explicit confirmation."
    )
    allowed_tools = HomeServicesAgent.allowed_tools

    def _health_service(self, service_name_or_id: Any) -> bool:
        services = pd.read_csv(DATA_DIR / "services.csv")
        query = str(service_name_or_id).strip().lower()
        matches = services[
            (services["service_id"].str.lower() == query)
            | (services["service_name"].str.lower() == query)
        ]
        return not matches.empty and matches.iloc[0]["category"] == "Health"

    def handle(self, request: dict[str, Any]) -> dict[str, Any]:
        action = request.get("action")
        if action == "search":
            fields = _missing(request, ["service_name_or_id", "area"])
            if fields:
                return _needs_fields(self, fields)
            if not self._health_service(request["service_name_or_id"]):
                return self._base_response("failed", "That is not a health service in the clean catalogue.", error="not_health_service")
            result = self._call_tool("search_providers", search_providers, service_name_or_id=request["service_name_or_id"], area=request["area"])
            return self._finish_tool_result(result)

        if action == "availability":
            fields = _missing(request, ["provider_id", "date"])
            if fields:
                return _needs_fields(self, fields)
            providers = pd.read_csv(DATA_DIR / "providers.csv")
            rows = providers[providers["provider_id"] == request["provider_id"]]
            if rows.empty or rows.iloc[0]["category"] != "Health":
                return self._base_response("failed", "That provider is not a health provider in the clean data.", error="not_health_provider")
            result = self._call_tool("check_availability", check_availability, provider_id=request["provider_id"], date=request["date"])
            return self._finish_tool_result(result)

        if action == "create_booking":
            fields = _missing(request, ["customer_id", "provider_id", "service_id", "date", "slot", "area", "quoted_price_pkr"])
            if fields:
                return _needs_fields(self, fields)
            if not self._health_service(request["service_id"]):
                return self._base_response("failed", "Only health services can be booked through this agent.", error="not_health_service")
            if request.get("confirmed") is not True:
                return _confirmation(self, "create this health appointment")
            booking_args = {key: request[key] for key in ["customer_id", "provider_id", "service_id", "date", "slot", "area", "quoted_price_pkr", "confirmed"]}
            booking_args.update({key: request[key] for key in ["session_id", "confirmation_id"] if key in request})
            booking_args["db_path"] = request.get("db_path")
            result = self._call_tool("create_booking", create_booking, **booking_args)
            return self._finish_tool_result(result)

        if action == "cancel_booking":
            fields = _missing(request, ["booking_id", "customer_id"])
            if fields:
                return _needs_fields(self, fields)
            if request.get("confirmed") is not True:
                return _confirmation(self, "cancel this health appointment")
            cancellation_args = {"booking_id": request["booking_id"], "customer_id": request["customer_id"], "confirmed": request["confirmed"], "db_path": request.get("db_path")}
            cancellation_args.update({key: request[key] for key in ["session_id", "confirmation_id"] if key in request})
            result = self._call_tool("cancel_booking", cancel_booking, **cancellation_args)
            return self._finish_tool_result(result)

        return self._base_response("needs_input", "Choose search, availability, create_booking, or cancel_booking.", missing_fields=["action"])


class PolicySupportAgent(SpecialistAgent):
    name = "Policy & Support Agent"
    role = "Answers policy and support questions from the Sahulat FAQ."
    instructions = (
        "Use only the policy retrieval tool. Do not invent policy details. "
        "Urgent safety issues must be escalated according to the FAQ."
    )
    allowed_tools = frozenset({"retrieve_policy"})

    def handle(self, request: dict[str, Any]) -> dict[str, Any]:
        query = request.get("query")
        if query in (None, ""):
            return _needs_fields(self, ["query"])
        result = self._call_tool("retrieve_policy", retrieve_policy, query=query)
        response = self._finish_tool_result(result)
        if response["status"] == "completed":
            lower_query = str(query).lower()
            answer = str(response.get("data", {}).get("answer", "")).lower()
            if "does not specify" in answer:
                response["message"] += " Please contact Sahulat support for clarification."
                response["escalation"] = "support_recommended"
            urgent = any(term in lower_query for term in ["urgent", "unsafe", "danger", "threat", "emergency"])
            if urgent:
                response["message"] += " The FAQ says urgent safety issues are escalated immediately."
                response["escalation"] = "urgent_safety"
        return response

