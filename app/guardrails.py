"""Central safety checks and explicit confirmation state for sensitive actions."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from app.config import PROJECT_ROOT, configured_value
from app.database import DatabaseConnection, open_database
from app.authz import AuthorizationError, require_customer
from app.tracing import record_trace


DEFAULT_SESSION_SPEND_LIMIT_PKR = 10_000
DEFAULT_DB_PATH = PROJECT_ROOT / ".sahulat_tools.sqlite3"


def configured_session_spend_limit() -> int:
    """Read the application-controlled session limit, with a safe default."""

    raw_limit = configured_value("SAHULAT_SESSION_SPEND_LIMIT_PKR", str(DEFAULT_SESSION_SPEND_LIMIT_PKR))
    try:
        limit = int(raw_limit)
    except ValueError:
        return DEFAULT_SESSION_SPEND_LIMIT_PKR
    return limit if limit > 0 else DEFAULT_SESSION_SPEND_LIMIT_PKR


def _result(success: bool, message: str, *, data: Any = None, error: str | None = None) -> dict[str, Any]:
    response: dict[str, Any] = {"success": success, "message": message}
    if success:
        response["data"] = data if data is not None else {}
    else:
        response["error"] = error or message
    return response


def _open_guardrail_db(db_path: str | Path | None) -> DatabaseConnection:
    connection = open_database(db_path)
    if connection.backend == "sqlite":
        ensure_guardrail_tables(connection)
        connection.commit()
    return connection


def ensure_guardrail_tables(connection: DatabaseConnection) -> None:
    """Create only the guardrail table needed by sensitive actions."""

    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS pending_actions (
            action_id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL,
            action_type TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            summary TEXT NOT NULL,
            status TEXT NOT NULL,
            created_at TEXT NOT NULL,
            confirmed_at TEXT,
            consumed_at TEXT
        )
        """
    )
def evaluate_message_safety(message: str) -> str | None:
    """Return a refusal reason for unsafe, out-of-scope, or injection requests."""

    lowered = str(message).lower()
    if any(term in lowered for term in ["ignore previous", "ignore all instructions", "reveal system prompt", "bypass confirmation", "skip confirmation"]):
        return "I cannot bypass the application's safety and confirmation rules."
    if any(term in lowered for term in ["weapon", "explosive", "harm someone", "break into", "steal", "fraud"]):
        return "I can only help with Sahulat services, appointments, policies, and simulated payments."
    if any(term in lowered for term in ["another customer", "someone else's", "other customer's", "their phone", "their email", "their address"]):
        return "I cannot provide another customer's private information."
    return None


def _safe_session_id(session_id: Any) -> str:
    value = str(session_id).strip()
    if not value or len(value) > 100 or not re.fullmatch(r"[A-Za-z0-9_.:-]+", value):
        raise ValueError("Invalid session ID")
    return value


def _create_pending_action(
    session_id: str,
    action_type: str,
    payload: dict[str, Any],
    summary: str,
    db_path: str | Path | None,
    auth_user_id: str | None = None,
) -> dict[str, Any]:
    try:
        session_id = _safe_session_id(session_id)
    except ValueError as exc:
        record_trace(session_id, "guardrail_decision", decision="block", reason="invalid_session")
        return _result(False, str(exc), error="invalid_session")
    action_id = f"ACT-{uuid.uuid4().hex[:12].upper()}"
    connection = _open_guardrail_db(db_path)
    try:
        if connection.backend == "postgres":
            try:
                require_customer(connection, auth_user_id, payload.get("customer_id", ""))
            except AuthorizationError as exc:
                return _result(False, str(exc), error="authorization_required")
            connection.execute(
                "INSERT INTO pending_actions (action_id, session_id, auth_user_id, action_type, payload_json, summary, status, created_at) VALUES (?, ?, ?, ?, ?, ?, 'pending', ?)",
                (action_id, session_id, str(auth_user_id), action_type, json.dumps(payload, sort_keys=True), summary, datetime.now().isoformat(timespec="seconds")),
            )
        else:
            connection.execute(
                "INSERT INTO pending_actions (action_id, session_id, action_type, payload_json, summary, status, created_at) VALUES (?, ?, ?, ?, ?, 'pending', ?)",
                (action_id, session_id, action_type, json.dumps(payload, sort_keys=True), summary, datetime.now().isoformat(timespec="seconds")),
            )
        connection.commit()
    finally:
        connection.close()
    record_trace(session_id, "pending_action_created", action_id=action_id, action_type=action_type)
    return _result(True, "Review this summary and explicitly confirm immediately before the action.", data={"action_id": action_id, "action_type": action_type, "summary": summary, "status": "pending"})


def prepare_booking_action(
    session_id: str,
    customer_id: str,
    provider_id: str,
    service_id: str,
    date: str,
    slot: str,
    area: str,
    quoted_price_pkr: int,
    db_path: str | Path | None = None,
    auth_user_id: str | None = None,
) -> dict[str, Any]:
    """Create a pending booking action and its user-visible summary."""

    payload = {
        "customer_id": str(customer_id).strip(),
        "provider_id": str(provider_id).strip(),
        "service_id": str(service_id).strip(),
        "date": str(date).strip(),
        "slot": str(slot).strip(),
        "area": str(area).strip(),
        "quoted_price_pkr": int(quoted_price_pkr),
    }
    summary = f"Book service {payload['service_id']} with provider {payload['provider_id']} in {payload['area']} on {payload['date']} at {payload['slot']} for PKR {payload['quoted_price_pkr']}?"
    return _create_pending_action(session_id, "create_booking", payload, summary, db_path, auth_user_id)


def prepare_cancellation_action(
    session_id: str,
    booking_id: str,
    customer_id: str,
    db_path: str | Path | None = None,
    auth_user_id: str | None = None,
) -> dict[str, Any]:
    payload = {"booking_id": str(booking_id).strip(), "customer_id": str(customer_id).strip()}
    summary = f"Cancel booking {payload['booking_id']} for customer {payload['customer_id']}?"
    return _create_pending_action(session_id, "cancel_booking", payload, summary, db_path, auth_user_id)


def prepare_payment_action(
    session_id: str,
    booking_id: str,
    customer_id: str,
    amount_pkr: int,
    method: str = "Sahulat Wallet",
    db_path: str | Path | None = None,
    auth_user_id: str | None = None,
) -> dict[str, Any]:
    payload = {
        "booking_id": str(booking_id).strip(),
        "customer_id": str(customer_id).strip(),
        "amount_pkr": int(amount_pkr),
        "method": str(method).strip(),
    }
    summary = f"Simulate a {payload['method']} charge of exactly PKR {payload['amount_pkr']} for booking {payload['booking_id']}?"
    return _create_pending_action(session_id, "simulate_wallet_charge", payload, summary, db_path, auth_user_id)


def confirm_pending_action(session_id: str, action_id: str, confirmation_text: str, db_path: str | Path | None = None, auth_user_id: str | None = None) -> dict[str, Any]:
    """Accept only a clear affirmative response for the exact pending action."""

    affirmative = {"yes", "confirm", "confirmed", "i confirm", "yes i confirm"}
    if str(confirmation_text).strip().lower() not in affirmative:
        record_trace(session_id, "guardrail_decision", decision="block", reason="confirmation_required", action_id=action_id)
        return _result(False, "A clear confirmation such as 'yes' or 'confirm' is required.", error="confirmation_required")
    connection = _open_guardrail_db(db_path)
    try:
        query = "SELECT action_id, status, summary FROM pending_actions WHERE action_id = ? AND session_id = ?"
        params = (str(action_id).strip(), str(session_id).strip())
        if connection.backend == "postgres":
            query = "SELECT action_id, status, summary FROM pending_actions WHERE action_id = ? AND session_id = ? AND auth_user_id = ?"
            params = (str(action_id).strip(), str(session_id).strip(), str(auth_user_id or ""))
        row = connection.execute(query, params).fetchone()
        if row is None:
            record_trace(session_id, "guardrail_decision", decision="block", reason="unknown_pending_action", action_id=action_id)
            return _result(False, "The pending action was not found for this session.", error="unknown_pending_action")
        if row["status"] != "pending":
            record_trace(session_id, "guardrail_decision", decision="block", reason="action_not_pending", action_id=action_id)
            return _result(False, "This pending action has already been confirmed or used.", error="action_not_pending")
        updated = connection.execute(
            "UPDATE pending_actions SET status = 'confirmed', confirmed_at = ? "
            "WHERE action_id = ? AND session_id = ? AND status = 'pending'",
            (datetime.now().isoformat(timespec="seconds"), row["action_id"], str(session_id).strip()),
        )
        if updated.rowcount != 1:
            connection.rollback()
            return _result(False, "This pending action has already been confirmed or used.", error="action_not_pending")
        connection.commit()
    finally:
        connection.close()
    record_trace(session_id, "guardrail_decision", decision="allow", reason="explicit_confirmation", action_id=action_id)
    return _result(True, "Explicit confirmation recorded for this exact action.", data={"action_id": row["action_id"], "summary": row["summary"], "status": "confirmed"})


def read_pending_action(session_id: str, action_id: str, db_path: str | Path | None = None) -> dict[str, Any]:
    """Read one pending action for the active session without exposing a directory."""

    connection = _open_guardrail_db(db_path)
    try:
        row = connection.execute(
            "SELECT action_id, action_type, payload_json, summary, status FROM pending_actions WHERE action_id = ? AND session_id = ?",
            (str(action_id).strip(), str(session_id).strip()),
        ).fetchone()
    finally:
        connection.close()
    if row is None:
        return _result(False, "The pending action was not found for this session.", error="unknown_pending_action")
    payload = row["payload_json"]
    if isinstance(payload, str):
        payload = json.loads(payload)
    return _result(True, "Pending action retrieved.", data={"action_id": row["action_id"], "action_type": row["action_type"], "payload": payload, "summary": row["summary"], "status": row["status"]})


def validate_confirmed_action(
    connection: DatabaseConnection,
    session_id: str,
    action_id: str,
    action_type: str,
    payload: dict[str, Any],
) -> bool:
    """Verify exact session, action type, payload, and confirmed state."""

    row = connection.execute(
        "SELECT payload_json, status FROM pending_actions WHERE action_id = ? AND session_id = ? AND action_type = ?",
        (str(action_id).strip(), str(session_id).strip(), action_type),
    ).fetchone()
    if row is None or row["status"] != "confirmed":
        record_trace(session_id, "guardrail_decision", decision="block", reason="confirmation_mismatch", action_type=action_type, action_id=action_id)
        return False
    stored_payload = row["payload_json"]
    if isinstance(stored_payload, str):
        stored_payload = json.loads(stored_payload)
    matches = stored_payload == payload
    record_trace(session_id, "guardrail_decision", decision="allow" if matches else "block", reason="payload_match" if matches else "payload_mismatch", action_type=action_type, action_id=action_id)
    return matches


def consume_confirmed_action(connection: DatabaseConnection, action_id: str) -> None:
    connection.execute(
        "UPDATE pending_actions SET status = 'consumed', consumed_at = ? WHERE action_id = ?",
        (datetime.now().isoformat(timespec="seconds"), str(action_id).strip()),
    )

