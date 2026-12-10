"""Server-authorized data access and booking lifecycle operations.

Every call re-checks the
Supabase role table using the authenticated UUID; a Streamlit session flag is
never treated as authorization. Booking mutations are centralized below and
are transactionally audited.
"""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime
from typing import Any

from app.authz import AuthorizationError, role_for_user, valid_user_id
from app.database import DatabaseConnection
from app.data_loader import load_clean_datasets
from app.tracing import record_trace


def require_admin(connection: DatabaseConnection, user_id: str | None) -> None:
    """Raise unless the current Auth UUID has a database-backed admin role."""

    if connection.backend != "postgres" or not valid_user_id(user_id):
        raise AuthorizationError("A verified administrator session is required.")
    if role_for_user(connection, user_id) != "admin":
        raise AuthorizationError("This account is not authorized for administration.")


def _authorized(connection: DatabaseConnection, user_id: str | None) -> None:
    require_admin(connection, user_id)


def _rows(connection: DatabaseConnection, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    return [dict(row) for row in connection.execute(sql, params).fetchall()]


def _table_exists(connection: DatabaseConnection, table: str) -> bool:
    if connection.backend == "postgres":
        return bool(connection.execute(
            "SELECT 1 FROM information_schema.tables WHERE table_schema = current_schema() AND table_name = ?",
            (table,),
        ).fetchone())
    return bool(connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name = ?", (table,)).fetchone())


def _column_exists(connection: DatabaseConnection, table: str, column: str) -> bool:
    if connection.backend == "postgres":
        return bool(connection.execute(
            "SELECT 1 FROM information_schema.columns WHERE table_schema = current_schema() AND table_name = ? AND column_name = ?",
            (table, column),
        ).fetchone())
    return any(str(row[1]) == column for row in connection.execute(f"PRAGMA table_info({table})").fetchall())


def _effective_status_sql(connection: DatabaseConnection) -> str:
    # Overrides are a legacy customer-flow table. This helper only resolves
    # effective display status for read-only views; lifecycle mutations use
    # the guarded path below.
    return "COALESCE(o.status, b.status)" if _table_exists(connection, "booking_status_overrides") else "b.status"


def _customer_reference_status_sql(connection: DatabaseConnection) -> str:
    checks = []
    if _table_exists(connection, "app_customers"):
        checks.append("EXISTS (SELECT 1 FROM app_customers ac WHERE ac.customer_id = b.customer_id)")
    if _table_exists(connection, "reference_customers"):
        checks.append("EXISTS (SELECT 1 FROM reference_customers rc WHERE rc.customer_id = b.customer_id)")
    if not checks:
        return "'Unknown customer reference' AS customer_reference_status"
    return "CASE WHEN " + " OR ".join(checks) + " THEN 'Valid customer reference' ELSE 'Orphaned historical reference' END AS customer_reference_status"


def _customer_reference_exists(connection: DatabaseConnection, customer_id: str) -> bool:
    checks = []
    params: list[Any] = []
    for table in ("app_customers", "reference_customers"):
        if _table_exists(connection, table):
            checks.append(f"SELECT 1 FROM {table} WHERE customer_id = ?")
            params.append(str(customer_id))
    if not checks:
        return False
    return bool(connection.execute(" UNION ALL ".join(checks) + " LIMIT 1", tuple(params)).fetchone())


def dashboard_stats(connection: DatabaseConnection, user_id: str | None) -> dict[str, Any]:
    _authorized(connection, user_id)
    status = _effective_status_sql(connection)
    totals = connection.execute(
        f"""SELECT COUNT(*) AS total_bookings,
            SUM(CASE WHEN {status} = 'Pending' THEN 1 ELSE 0 END) AS pending_bookings,
            SUM(CASE WHEN {status} = 'Confirmed' THEN 1 ELSE 0 END) AS confirmed_bookings,
            SUM(CASE WHEN {status} = 'Rejected' THEN 1 ELSE 0 END) AS rejected_bookings,
            SUM(CASE WHEN {status} = 'Completed' THEN 1 ELSE 0 END) AS completed_bookings,
            SUM(CASE WHEN {status} = 'Cancelled' THEN 1 ELSE 0 END) AS cancelled_bookings
            FROM app_bookings b LEFT JOIN booking_status_overrides o ON o.booking_id = b.booking_id"""
        if _table_exists(connection, "booking_status_overrides") else
        """SELECT COUNT(*) AS total_bookings,
            SUM(CASE WHEN b.status = 'Pending' THEN 1 ELSE 0 END) AS pending_bookings,
            SUM(CASE WHEN b.status = 'Confirmed' THEN 1 ELSE 0 END) AS confirmed_bookings,
            SUM(CASE WHEN b.status = 'Rejected' THEN 1 ELSE 0 END) AS rejected_bookings,
            SUM(CASE WHEN b.status = 'Completed' THEN 1 ELSE 0 END) AS completed_bookings,
            SUM(CASE WHEN b.status = 'Cancelled' THEN 1 ELSE 0 END) AS cancelled_bookings
            FROM app_bookings b""",
    ).fetchone()
    customer_count = connection.execute(
        "SELECT (SELECT COUNT(*) FROM app_customers) + (SELECT COUNT(*) FROM reference_customers) AS total"
    ).fetchone()["total"]
    provider_count = connection.execute("SELECT COUNT(*) AS total FROM (SELECT provider_id FROM app_bookings GROUP BY provider_id) p").fetchone()["total"]
    payment_total = connection.execute(
        "SELECT COALESCE(SUM(amount_pkr), 0) AS total FROM simulated_payments"
    ).fetchone()["total"]
    result = {key: int(value or 0) for key, value in dict(totals).items()}
    result.update(total_customers=int(customer_count or 0), total_providers=int(provider_count or 0), simulated_payment_total_pkr=int(payment_total or 0))
    return result


def booking_rows(connection: DatabaseConnection, user_id: str | None, search: str = "", status: str = "All", limit: int = 50, offset: int = 0) -> list[dict[str, Any]]:
    _authorized(connection, user_id)
    effective = _effective_status_sql(connection)
    clauses, params = [], []
    if search.strip():
        term = f"%{search.strip()}%"; clauses.append("(b.booking_id LIKE ? OR b.customer_id LIKE ? OR b.provider_id LIKE ? OR b.service_id LIKE ?)"); params.extend([term] * 4)
    if status != "All": clauses.append(f"{effective} = ?"); params.append(status)
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    join = " LEFT JOIN booking_status_overrides o ON o.booking_id = b.booking_id" if _table_exists(connection, "booking_status_overrides") else ""
    params.extend([max(1, min(int(limit), 100)), max(0, int(offset))])
    rejection = ", o.rejection_reason" if _column_exists(connection, "booking_status_overrides", "rejection_reason") else ""
    reference_status = _customer_reference_status_sql(connection)
    return _rows(connection, f"SELECT b.booking_id, b.customer_id, b.provider_id, b.service_id, b.area, b.scheduled_date, b.slot, b.quoted_price_pkr, {effective} AS status, {reference_status}, b.booked_at{rejection} FROM app_bookings b{join}{where} ORDER BY CASE WHEN {effective} = 'Pending' THEN 0 ELSE 1 END, b.scheduled_date DESC LIMIT ? OFFSET ?", tuple(params))


def count_bookings(connection: DatabaseConnection, user_id: str | None, search: str = "", status: str = "All") -> int:
    _authorized(connection, user_id)
    effective = _effective_status_sql(connection); clauses, params = [], []
    if search.strip():
        term = f"%{search.strip()}%"; clauses.append("(b.booking_id LIKE ? OR b.customer_id LIKE ? OR b.provider_id LIKE ? OR b.service_id LIKE ?)"); params.extend([term] * 4)
    if status != "All": clauses.append(f"{effective} = ?"); params.append(status)
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    join = " LEFT JOIN booking_status_overrides o ON o.booking_id = b.booking_id" if _table_exists(connection, "booking_status_overrides") else ""
    return int(connection.execute(f"SELECT COUNT(*) AS total FROM app_bookings b{join}{where}", tuple(params)).fetchone()["total"])


def customer_rows(connection: DatabaseConnection, user_id: str | None, search: str = "", source: str = "All") -> list[dict[str, Any]]:
    _authorized(connection, user_id)
    parts = []
    if source in {"All", "Application"}: parts.append("SELECT customer_id, full_name, email, phone, area, city, preferred_language, 'Application' AS source FROM app_customers")
    if source in {"All", "Synthetic reference"}: parts.append("SELECT customer_id, full_name, email, phone, area, city, preferred_language, 'Synthetic reference' AS source FROM reference_customers")
    query = " UNION ALL ".join(parts); params: tuple[Any, ...] = ()
    if search.strip():
        query = f"SELECT * FROM ({query}) customers WHERE customer_id LIKE ? OR full_name LIKE ? OR email LIKE ? OR area LIKE ?"; term = f"%{search.strip()}%"; params = (term,) * 4
    return _rows(connection, query + " ORDER BY full_name", params)


def payment_rows(connection: DatabaseConnection, user_id: str | None) -> list[dict[str, Any]]:
    _authorized(connection, user_id)
    return _rows(connection, "SELECT payment_id, booking_id, customer_id, amount_pkr, method, paid_at FROM simulated_payments ORDER BY paid_at DESC")


def booking_audit_rows(connection: DatabaseConnection, user_id: str | None) -> list[dict[str, Any]]:
    """Return persisted booking lifecycle audit events for authorized admins."""

    _authorized(connection, user_id)
    if not _table_exists(connection, "booking_admin_audit_logs"):
        return []
    return _rows(connection, "SELECT audit_id, booking_id, previous_status, new_status, admin_user_id, reason, operation_result, created_at FROM booking_admin_audit_logs ORDER BY created_at DESC LIMIT 500")


STATUS_PENDING = "Pending"
STATUS_CONFIRMED = "Confirmed"
STATUS_REJECTED = "Rejected"
STATUS_COMPLETED = "Completed"
STATUS_CANCELLED = "Cancelled"
ADMIN_TRANSITIONS = {
    STATUS_PENDING: {STATUS_CONFIRMED, STATUS_REJECTED, STATUS_CANCELLED},
    STATUS_CONFIRMED: {STATUS_COMPLETED, STATUS_CANCELLED},
}


def valid_status_transition(previous_status: str, new_status: str) -> bool:
    """Return whether a lifecycle transition is allowed for an app booking."""

    return new_status in ADMIN_TRANSITIONS.get(previous_status, set())


def _effective_booking(connection: DatabaseConnection, booking_id: str, *, lock: bool = False) -> dict[str, Any] | None:
    # Lock only the booking row; PostgreSQL rejects a plain FOR UPDATE on the
    # nullable side of the LEFT JOIN to booking_status_overrides.
    lock_sql = " FOR UPDATE OF b" if lock and connection.backend == "postgres" else ""
    row = connection.execute(
        "SELECT b.booking_id, b.customer_id, b.provider_id, b.service_id, b.area, "
        "b.scheduled_date, b.slot, b.status AS base_status, b.quoted_price_pkr, b.booked_at, "
        "COALESCE(o.status, b.status) AS status, o.rejection_reason "
        "FROM app_bookings b LEFT JOIN booking_status_overrides o ON o.booking_id = b.booking_id "
        "WHERE b.booking_id = ?" + lock_sql,
        (str(booking_id).strip(),),
    ).fetchone()
    return dict(row) if row else None


def mutate_booking_status(
    connection: DatabaseConnection,
    user_id: str | None,
    booking_id: str,
    new_status: str,
    *,
    confirmed: bool,
    reason: str = "",
) -> dict[str, Any]:
    """Authorize and atomically mutate one app booking lifecycle state.

    This function is intentionally the only admin booking mutation entry point.
    It is safe to call directly from an API/tool in the future because it does
    not trust Streamlit state or frontend-selected status.
    """

    try:
        _authorized(connection, user_id)
    except AuthorizationError as exc:
        return {"success": False, "message": str(exc), "error": "authorization_required"}
    if not valid_user_id(user_id):
        return {"success": False, "message": "A verified administrator identity is required.", "error": "authorization_required"}
    normalized = str(new_status).strip().title()
    if normalized not in {STATUS_CONFIRMED, STATUS_REJECTED, STATUS_COMPLETED, STATUS_CANCELLED}:
        return {"success": False, "message": "Unsupported booking status.", "error": "invalid_status"}
    if confirmed is not True:
        return {"success": False, "message": "Explicit administrator confirmation is required.", "error": "confirmation_required"}
    if normalized == STATUS_REJECTED and not str(reason).strip():
        return {"success": False, "message": "A rejection reason is required.", "error": "rejection_reason_required"}
    if not _table_exists(connection, "booking_admin_audit_logs"):
        return {"success": False, "message": "Booking administration is unavailable until migration 0005 is applied.", "error": "audit_schema_required"}

    try:
        booking = _effective_booking(connection, booking_id, lock=True)
        if booking is None:
            return {"success": False, "message": "The booking was not found.", "error": "unknown_booking"}
        if not _customer_reference_exists(connection, str(booking["customer_id"])):
            return {"success": False, "message": "This booking has no current customer profile and is retained as read-only historical data.", "error": "historical_booking_read_only"}
        previous = str(booking["status"])
        if not valid_status_transition(previous, normalized):
            return {"success": False, "message": f"The transition {previous} → {normalized} is not allowed.", "error": "invalid_status_transition"}

        # Confirmation is the point at which a pending reservation becomes a
        # provider commitment. Revalidate immutable catalogue data and the
        # database slot under the same transaction/row lock.
        if normalized == STATUS_CONFIRMED:
            datasets = load_clean_datasets()
            providers = datasets["providers"]
            services = datasets["services"]
            availability = datasets["provider_availability"]
            provider = providers[providers["provider_id"] == booking["provider_id"]]
            service = services[services["service_id"] == booking["service_id"]]
            slot_available = availability[
                (availability["provider_id"] == booking["provider_id"])
                & (availability["date"] == str(booking["scheduled_date"]))
                & (availability["slot"] == str(booking["slot"])[:5])
            ]
            if provider.empty or service.empty or slot_available.empty:
                return {"success": False, "message": "The provider is no longer available for this appointment slot.", "error": "slot_unavailable"}
            conflict = connection.execute(
                "SELECT booking_id FROM app_bookings "
                "WHERE provider_id = ? AND scheduled_date = ? AND slot = ? "
                "AND booking_id <> ? AND status NOT IN ('Cancelled', 'Rejected') LIMIT 1",
                (booking["provider_id"], booking["scheduled_date"], booking["slot"], booking["booking_id"]),
            ).fetchone()
            if conflict:
                return {"success": False, "message": "Another active booking already occupies this provider slot.", "error": "booking_conflict"}

        timestamp = datetime.now().isoformat(timespec="seconds")
        updated = connection.execute(
            "UPDATE app_bookings SET status = ? WHERE booking_id = ? AND status = ?",
            (normalized, booking["booking_id"], booking["base_status"]),
        )
        if updated.rowcount != 1:
            connection.rollback()
            return {"success": False, "message": "The booking changed before this operation completed. Refresh and try again.", "error": "concurrent_update"}
        connection.execute(
            "INSERT INTO booking_status_overrides (booking_id, status, rejection_reason, updated_at) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(booking_id) DO UPDATE SET status = excluded.status, rejection_reason = excluded.rejection_reason, updated_at = excluded.updated_at",
            (booking["booking_id"], normalized, str(reason).strip() or None, timestamp),
        )
        audit_id = f"BAUD-{uuid.uuid4().hex[:16].upper()}"
        connection.execute(
            "INSERT INTO booking_admin_audit_logs "
            "(audit_id, booking_id, previous_status, new_status, admin_user_id, reason, operation_result, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, 'success', ?)",
            (audit_id, booking["booking_id"], previous, normalized, str(user_id), str(reason).strip() or None, timestamp),
        )
        connection.commit()
    except Exception as exc:
        connection.rollback()
        if type(exc).__name__ in {"IntegrityError", "UniqueViolation", "ExclusionViolation"}:
            return {"success": False, "message": "The booking could not be updated because the provider slot is already occupied.", "error": "booking_conflict"}
        raise
    record_trace(f"admin-{str(user_id)[:12]}", "admin_booking_mutation", booking_id=booking["booking_id"], previous_status=previous, new_status=normalized, outcome="success")
    return {"success": True, "message": f"Booking {booking['booking_id']} is now {normalized}.", "data": {"booking_id": booking["booking_id"], "previous_status": previous, "status": normalized, "reason": str(reason).strip() or None}}


def record_admin_access(user_id: str | None, action: str, outcome: str = "allowed") -> None:
    """Write only a hashed operator reference to the existing sanitized trace."""

    ref = hashlib.sha256(str(user_id).encode("utf-8")).hexdigest()[:12]
    record_trace(f"admin-{ref}", "admin_access", action=action, outcome=outcome, operator_ref=ref)
