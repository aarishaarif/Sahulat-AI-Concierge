"""Safe, data-backed tools used by future Sahulat agents.

The supplied CSV files and FAQ are read-only. New bookings, cancellation
overrides, and simulated payments are stored through the configured persistence
adapter so the tools have a
small persistence boundary ready for the application layer.
"""

from __future__ import annotations

import sqlite3
import re
from functools import lru_cache
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd

from app.config import DATA_DIR, PROJECT_ROOT
from app.database import DatabaseConnection, is_integrity_error, open_database
from app.authz import AuthorizationError, assign_customer_role, link_new_customer, require_customer, valid_user_id
from app.data_loader import load_clean_datasets
from app.guardrails import (
    DEFAULT_SESSION_SPEND_LIMIT_PKR,
    configured_session_spend_limit,
    consume_confirmed_action,
    ensure_guardrail_tables,
    validate_confirmed_action,
)
from app.tracing import traced_tool


DEFAULT_DB_PATH = PROJECT_ROOT / ".sahulat_tools.sqlite3"
FAQ_PATH = DATA_DIR / "sahulat_policies_faq.md"


def _result(success: bool, message: str, *, data: Any = None, error: str | None = None) -> dict[str, Any]:
    """Return the common tool response shape."""

    response: dict[str, Any] = {"success": success, "message": message}
    if success:
        response["data"] = data if data is not None else {}
    else:
        response["error"] = error or message
    return response


def _clean_text(value: Any) -> str:
    if value is None or pd.isna(value):
        return ""
    return str(value).strip()


def _normalized(value: Any) -> str:
    return " ".join(_clean_text(value).lower().split())


def _valid_date(value: Any) -> bool:
    try:
        datetime.strptime(_clean_text(value), "%Y-%m-%d")
        return True
    except (TypeError, ValueError):
        return False


def _valid_slot(value: Any) -> bool:
    try:
        datetime.strptime(_clean_text(value), "%H:%M")
        return True
    except (TypeError, ValueError):
        return False


def _open_database(db_path: str | Path | None) -> DatabaseConnection:
    connection = open_database(db_path)
    if connection.backend != "sqlite":
        return connection
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS app_bookings (
            booking_id TEXT PRIMARY KEY,
            customer_id TEXT NOT NULL,
            provider_id TEXT NOT NULL,
            service_id TEXT NOT NULL,
            area TEXT NOT NULL,
            scheduled_date TEXT NOT NULL,
            slot TEXT NOT NULL,
            status TEXT NOT NULL,
            quoted_price_pkr INTEGER NOT NULL,
            booked_at TEXT NOT NULL,
            channel TEXT NOT NULL
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS app_customers (
            customer_id TEXT PRIMARY KEY,
            full_name TEXT NOT NULL,
            email TEXT,
            phone TEXT,
            email_normalized TEXT UNIQUE,
            phone_normalized TEXT UNIQUE,
            area TEXT NOT NULL,
            city TEXT NOT NULL,
            preferred_language TEXT NOT NULL,
            created_at TEXT NOT NULL
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS booking_status_overrides (
            booking_id TEXT PRIMARY KEY,
            status TEXT NOT NULL,
            rejection_reason TEXT,
            updated_at TEXT NOT NULL
        )
        """
    )
    if connection.backend == "sqlite":
        columns = {str(row[1]) for row in connection.execute("PRAGMA table_info(booking_status_overrides)").fetchall()}
        if "rejection_reason" not in columns:
            connection.execute("ALTER TABLE booking_status_overrides ADD COLUMN rejection_reason TEXT")
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS simulated_payments (
            payment_id TEXT PRIMARY KEY,
            booking_id TEXT NOT NULL,
            customer_id TEXT NOT NULL,
            amount_pkr INTEGER NOT NULL,
            method TEXT NOT NULL,
            paid_at TEXT NOT NULL
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS session_spend (
            session_id TEXT PRIMARY KEY,
            total_spent_pkr INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    connection.execute(
        """
        CREATE TABLE IF NOT EXISTS session_context (
            session_id TEXT PRIMARY KEY,
            area TEXT,
            preferred_language TEXT,
            updated_at TEXT NOT NULL
        )
        """
    )
    ensure_guardrail_tables(connection)
    connection.executescript("""
        CREATE INDEX IF NOT EXISTS idx_app_bookings_customer ON app_bookings(customer_id);
        CREATE INDEX IF NOT EXISTS idx_app_bookings_provider_slot ON app_bookings(provider_id, scheduled_date, slot);
        CREATE INDEX IF NOT EXISTS idx_booking_overrides_booking ON booking_status_overrides(booking_id);
        CREATE INDEX IF NOT EXISTS idx_payments_booking ON simulated_payments(booking_id);
    """)
    connection.commit()
    return connection


def _authorize_customer(connection: DatabaseConnection, customer_id: str, auth_user_id: str | None) -> dict[str, Any] | None:
    try:
        require_customer(connection, auth_user_id, customer_id)
        return None
    except AuthorizationError as exc:
        return _result(False, str(exc), error="authorization_required")


def _next_id(connection: DatabaseConnection, table: str, prefix: str, column: str) -> str:
    if connection.backend == "postgres":
        sequences = {
            "CAPP": "app_customer_id_seq",
            "BAPP": "app_booking_id_seq",
            "TAPP": "simulated_payment_id_seq",
        }
        sequence = sequences.get(prefix)
        if sequence:
            row = connection.execute("SELECT nextval(?::regclass) AS value", (sequence,)).fetchone()
            return f"{prefix}{int(row['value']):06d}"
    row = connection.execute(
        f"SELECT {column} FROM {table} WHERE {column} LIKE ? ORDER BY {column} DESC LIMIT 1",
        (f"{prefix}%",),
    ).fetchone()
    last_number = int(row[0][len(prefix) :]) if row else 0
    return f"{prefix}{last_number + 1:06d}"


def _provider_row(datasets: dict[str, pd.DataFrame], provider_id: str) -> pd.Series | None:
    rows = datasets["providers"][datasets["providers"]["provider_id"] == provider_id]
    return rows.iloc[0] if not rows.empty else None


def _service_row(datasets: dict[str, pd.DataFrame], service_id: str) -> pd.Series | None:
    rows = datasets["services"][datasets["services"]["service_id"] == service_id]
    return rows.iloc[0] if not rows.empty else None


def _normalize_email(value: Any) -> str:
    return _clean_text(value).lower()


def _normalize_phone(value: Any) -> str:
    """Return one canonical Pakistani mobile format: 03XXXXXXXXX."""

    digits = "".join(character for character in _clean_text(value) if character.isdigit())
    if not digits:
        return ""
    if digits.startswith("0092"):
        digits = "0" + digits[4:]
    elif digits.startswith("92"):
        digits = "0" + digits[2:]
    elif digits.startswith("3") and len(digits) == 10:
        digits = "0" + digits
    return digits


def _valid_email(value: str) -> bool:
    return bool(re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", value))


def _valid_phone(value: str) -> bool:
    return bool(re.fullmatch(r"03\d{9}", value))


def _customer_exists(
    datasets: dict[str, pd.DataFrame],
    customer_id: str,
    connection: sqlite3.Connection | None = None,
) -> bool:
    """Recognize both read-only CSV customers and app-registered customers."""

    if customer_id in set(datasets["customers"]["customer_id"]):
        return True
    if connection is None:
        return False
    return connection.execute(
        "SELECT 1 FROM app_customers WHERE customer_id = ?", (customer_id,)
    ).fetchone() is not None


def _booking_customer_exists(
    datasets: dict[str, pd.DataFrame],
    customer_id: str,
    connection: DatabaseConnection,
) -> bool:
    """Recognize only current application or reference customer records."""

    if customer_id in set(datasets["customers"]["customer_id"]):
        return True
    if connection.backend == "postgres":
        return bool(connection.execute(
            "SELECT 1 FROM app_customers WHERE customer_id = ? "
            "UNION ALL SELECT 1 FROM reference_customers WHERE customer_id = ? LIMIT 1",
            (customer_id, customer_id),
        ).fetchone())
    return bool(connection.execute(
        "SELECT 1 FROM app_customers WHERE customer_id = ?", (customer_id,)
    ).fetchone())


@traced_tool("register_customer")
def register_customer(
    full_name: str,
    area: str,
    email: str = "",
    phone: str = "",
    city: str = "Karachi",
    preferred_language: str = "English",
    db_path: str | Path | None = None,
    auth_user_id: str | None = None,
) -> dict[str, Any]:
    """Register a customer profile and optionally link it to Supabase Auth."""

    full_name = _clean_text(full_name)
    area = _clean_text(area)
    email = _clean_text(email)
    phone = _clean_text(phone)
    city = _clean_text(city) or "Karachi"
    preferred_language = _clean_text(preferred_language) or "English"
    email_normalized = _normalize_email(email) if email else None
    phone_normalized = _normalize_phone(phone) if phone else None

    if not full_name or not area:
        return _result(False, "Full name and area are required.", error="missing_customer_field")
    if not email_normalized and not phone_normalized:
        return _result(False, "An email address or phone number is required for duplicate prevention.", error="contact_required")
    if email and not _valid_email(email_normalized):
        return _result(False, "Email address is invalid.", error="invalid_email")
    if phone and not _valid_phone(phone_normalized):
        return _result(False, "Phone must be a Pakistani mobile number such as 03001234567 or +923001234567.", error="invalid_phone")

    datasets = load_clean_datasets()
    existing_emails = {_normalize_email(value) for value in datasets["customers"]["email"] if _normalize_email(value)}
    existing_phones = {_normalize_phone(value) for value in datasets["customers"]["phone"] if _normalize_phone(value)}
    if email_normalized and email_normalized in existing_emails:
        return _result(False, "A customer with that email already exists.", error="duplicate_customer")
    if phone_normalized and phone_normalized in existing_phones:
        return _result(False, "A customer with that phone number already exists.", error="duplicate_customer")

    connection = _open_database(db_path)
    try:
        if connection.backend == "postgres":
            column = connection.execute(
                "SELECT 1 FROM information_schema.columns WHERE table_schema = current_schema() AND table_name = 'app_customers' AND column_name = 'auth_user_id'"
            ).fetchone()
            if not column or not auth_user_id:
                return _result(False, "Secure account linking is not available until authentication setup is complete.", error="authentication_schema_required")
        duplicate = None
        duplicate_field = None
        if email_normalized:
            duplicate = connection.execute(
                "SELECT customer_id FROM app_customers WHERE email_normalized = ?",
                (email_normalized,),
            ).fetchone()
            duplicate_field = "email" if duplicate else None
        if not duplicate and phone_normalized:
            duplicate = connection.execute(
                "SELECT customer_id FROM app_customers WHERE phone_normalized = ?",
                (phone_normalized,),
            ).fetchone()
            duplicate_field = "phone" if duplicate else None
        if duplicate:
            return _result(False, f"A registered customer with that {duplicate_field} already exists.", error="duplicate_customer")
        customer_id = _next_id(connection, "app_customers", "CAPP", "customer_id")
        customer_columns = """INSERT INTO app_customers
               (customer_id, full_name, email, phone, email_normalized,
                phone_normalized, area, city, preferred_language, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"""
        connection.execute(customer_columns, (customer_id, full_name, email or None, phone or None, email_normalized, phone_normalized, area, city, preferred_language, datetime.now().isoformat(timespec="seconds")))
        if connection.backend == "postgres":
            link_new_customer(connection, str(auth_user_id), customer_id)
            assign_customer_role(connection, str(auth_user_id))
        connection.commit()
    except Exception as exc:
        if not is_integrity_error(exc):
            raise
        connection.rollback()
        error_text = str(exc).lower()
        if "phone_normalized" in error_text:
            return _result(False, "A registered customer with that phone already exists.", error="duplicate_phone")
        if "email_normalized" in error_text:
            return _result(False, "A registered customer with that email already exists.", error="duplicate_email")
        return _result(False, "The customer could not be registered because of a database constraint.", error="customer_database_error")
    finally:
        connection.close()

    return _result(True, "Customer registered successfully.", data={"customer_id": customer_id, "origin": "app_registered"})


def validate_customer_id(customer_id: str, db_path: str | Path | None = None) -> dict[str, Any]:
    """Validate one supplied ID without exposing a customer directory."""

    customer_id = _clean_text(customer_id)
    if not customer_id:
        return _result(False, "Customer ID is required.", error="missing_customer")
    if not customer_id.startswith(("C", "c")) or not customer_id[1:].isalnum():
        return _result(False, "Customer ID format is invalid.", error="invalid_customer_id")

    datasets = load_clean_datasets()
    connection = _open_database(db_path)
    try:
        if customer_id in set(datasets["customers"]["customer_id"]):
            origin = "supplied"
        elif connection.execute("SELECT 1 FROM app_customers WHERE customer_id = ?", (customer_id,)).fetchone():
            origin = "app_registered"
        else:
            return _result(False, "Customer ID was not found. Check the ID and try again.", error="unknown_customer")
    finally:
        connection.close()
    return _result(True, "Customer ID validated.", data={"customer_id": customer_id, "origin": origin})


def _provider_serves_area(provider: pd.Series, area: str) -> bool:
    areas = {_normalized(item) for item in _clean_text(provider["areas_served"]).split(";")}
    return _normalized(area) in areas


@traced_tool("search_providers")
def search_providers(service_name_or_id: str, area: str) -> dict[str, Any]:
    """Find real providers for a service and area without returning PII."""

    service_query = _normalized(service_name_or_id)
    area_query = _normalized(area)
    if not service_query or not area_query:
        return _result(False, "Service and area are required.", error="missing_service_or_area")

    datasets = load_clean_datasets()
    services = datasets["services"]
    matches = services[
        (services["service_id"].str.lower() == service_query)
        | (services["service_name"].str.lower() == service_query)
    ]
    if matches.empty:
        return _result(False, "The requested service was not found in the service catalogue.", error="unknown_service")

    service = matches.iloc[0]
    providers = datasets["providers"]
    provider_matches = providers[
        (providers["service_id"] == service["service_id"])
        & providers["areas_served"].map(
            lambda value: area_query in {_normalized(item) for item in _clean_text(value).split(";")}
        )
    ]
    data = {
        "service": {
            "service_id": service["service_id"],
            "service_name": service["service_name"],
            "category": service["category"],
            "min_price_pkr": int(service["min_price_pkr"]),
            "max_price_pkr": int(service["max_price_pkr"]),
        },
        "area": _clean_text(area),
        "providers": [
            {
                "provider_id": row["provider_id"],
                "provider_name": row["provider_name"],
                "rating_avg": float(row["rating_avg"]),
                "years_experience": int(row["years_experience"]),
                "verified": bool(row["verified"]),
            }
            for _, row in provider_matches.iterrows()
        ],
    }
    if not data["providers"]:
        return _result(False, "No provider in the clean data serves that service and area.", data=data, error="no_matching_provider")
    return _result(True, f"Found {len(data['providers'])} matching provider(s).", data=data)


@traced_tool("check_availability")
def check_availability(provider_id: str, date: str) -> dict[str, Any]:
    """Return only date slots that exist in the clean availability data."""

    provider_id = _clean_text(provider_id)
    date = _clean_text(date)
    if not provider_id or not date:
        return _result(False, "Provider ID and date are required.", error="missing_provider_or_date")
    if not _valid_date(date):
        return _result(False, "Date must use YYYY-MM-DD format.", error="invalid_date")

    datasets = load_clean_datasets()
    if _provider_row(datasets, provider_id) is None:
        return _result(False, "The provider was not found in the clean data.", error="unknown_provider")
    rows = datasets["provider_availability"]
    matches = rows[(rows["provider_id"] == provider_id) & (rows["date"] == date)]
    slots = sorted(matches["slot"].tolist())
    if not slots:
        return _result(False, "No availability exists for this provider on that date.", data={"provider_id": provider_id, "date": date, "slots": []}, error="no_availability")
    return _result(True, f"Found {len(slots)} available slot(s).", data={"provider_id": provider_id, "date": date, "slots": slots})


def _source_booking(datasets: dict[str, pd.DataFrame], booking_id: str) -> dict[str, Any] | None:
    rows = datasets["bookings"][datasets["bookings"]["booking_id"] == booking_id]
    if rows.empty:
        return None
    row = rows.iloc[0]
    scheduled = _clean_text(row["scheduled_for"])
    return {
        "booking_id": row["booking_id"],
        "customer_id": row["customer_id"],
        "provider_id": row["provider_id"],
        "service_id": row["service_id"],
        "area": row["area"],
        "scheduled_date": scheduled[:10],
        "slot": scheduled[11:16] if len(scheduled) >= 16 else "",
        "status": row["status"],
        "quoted_price_pkr": int(row["quoted_price_pkr"]),
    }


def _find_booking(connection: sqlite3.Connection, datasets: dict[str, pd.DataFrame], booking_id: str) -> dict[str, Any] | None:
    row = connection.execute("SELECT * FROM app_bookings WHERE booking_id = ?", (booking_id,)).fetchone()
    if row:
        return dict(row)
    return _source_booking(datasets, booking_id)


def _current_status(connection: sqlite3.Connection, booking: dict[str, Any]) -> str:
    override = connection.execute(
        "SELECT status FROM booking_status_overrides WHERE booking_id = ?", (booking["booking_id"],)
    ).fetchone()
    return override["status"] if override else booking["status"]


def _current_rejection_reason(connection: DatabaseConnection, booking: dict[str, Any]) -> str | None:
    if connection.backend == "postgres":
        column = connection.execute(
            "SELECT 1 FROM information_schema.columns WHERE table_schema = current_schema() "
            "AND table_name = 'booking_status_overrides' AND column_name = 'rejection_reason'"
        ).fetchone()
        if not column:
            return None
    row = connection.execute(
        "SELECT rejection_reason FROM booking_status_overrides WHERE booking_id = ?", (booking["booking_id"],)
    ).fetchone()
    return (row["rejection_reason"] if row else None) or None


@traced_tool("create_booking")
def create_booking(
    customer_id: str,
    provider_id: str,
    service_id: str,
    date: str,
    slot: str,
    area: str,
    quoted_price_pkr: int,
    confirmed: bool = False,
    db_path: str | Path | None = None,
    channel: str = "AI Assistant",
    session_id: str = "default",
    confirmation_id: str | None = None,
    auth_user_id: str | None = None,
) -> dict[str, Any]:
    """Create a new booking only after independent validation and confirmation."""

    values = [customer_id, provider_id, service_id, date, slot, area]
    if any(not _clean_text(value) for value in values):
        return _result(False, "All booking fields are required.", error="missing_booking_field")
    if confirmed is not True:
        return _result(False, "Explicit booking confirmation is required.", error="confirmation_required")
    if not _valid_date(date) or not _valid_slot(slot):
        return _result(False, "Date or slot format is invalid.", error="invalid_datetime")
    try:
        price = int(quoted_price_pkr)
    except (TypeError, ValueError):
        return _result(False, "Quoted price must be a whole-number PKR amount.", error="invalid_price")
    if price <= 0:
        return _result(False, "Quoted price must be positive.", error="invalid_price")

    datasets = load_clean_datasets()
    customer_id, provider_id, service_id, date, slot, area = map(_clean_text, values)
    provider = _provider_row(datasets, provider_id)
    service = _service_row(datasets, service_id)
    if provider is None or service is None:
        return _result(False, "Provider or service was not found in the clean data.", error="unknown_provider_or_service")
    if provider["service_id"] != service_id:
        return _result(False, "The provider does not offer the selected service.", error="service_provider_mismatch")
    if not _provider_serves_area(provider, area):
        return _result(False, "The provider does not serve the requested area.", error="area_not_served")
    availability = datasets["provider_availability"]
    if not ((availability["provider_id"] == provider_id) & (availability["date"] == date) & (availability["slot"] == slot)).any():
        return _result(False, "That provider/date/slot does not exist in the clean availability data.", error="slot_unavailable")
    if not int(service["min_price_pkr"]) <= price <= int(service["max_price_pkr"]):
        return _result(False, "The confirmed quote is outside the service price range.", error="price_out_of_range")

    connection = _open_database(db_path)
    try:
        denied = _authorize_customer(connection, customer_id, auth_user_id)
        if denied:
            return denied
        if not _booking_customer_exists(datasets, customer_id, connection):
            return _result(False, "The customer was not found in the supplied or registered customer records.", error="unknown_customer")
        conflict = connection.execute(
            """SELECT 1 FROM app_bookings
               WHERE provider_id = ? AND scheduled_date = ? AND slot = ? AND status NOT IN ('Cancelled', 'Rejected')""",
            (provider_id, date, slot),
        ).fetchone()
        source_conflict = datasets["bookings"][
            (datasets["bookings"]["provider_id"] == provider_id)
            & (datasets["bookings"]["scheduled_for"].str[:10] == date)
            & (datasets["bookings"]["scheduled_for"].str[11:16] == slot)
            & (~datasets["bookings"]["status"].eq("Cancelled"))
        ]
        if conflict or not source_conflict.empty:
            return _result(False, "That provider slot is already booked.", error="booking_conflict")
        confirmation_payload = {
            "customer_id": customer_id,
            "provider_id": provider_id,
            "service_id": service_id,
            "date": date,
            "slot": slot,
            "area": area,
            "quoted_price_pkr": price,
        }
        if confirmation_id is None or not validate_confirmed_action(connection, session_id, confirmation_id, "create_booking", confirmation_payload):
            return _result(False, "A matching, immediately preceding explicit booking confirmation is required.", error="confirmation_required")
        booking_id = _next_id(connection, "app_bookings", "BAPP", "booking_id")
        connection.execute(
            """INSERT INTO app_bookings
               (booking_id, customer_id, provider_id, service_id, area,
                scheduled_date, slot, status, quoted_price_pkr, booked_at, channel)
               VALUES (?, ?, ?, ?, ?, ?, ?, 'Pending', ?, ?, ?)""",
            (booking_id, customer_id, provider_id, service_id, area, date, slot, price, datetime.now().isoformat(timespec="seconds"), channel),
        )
        # The PostgreSQL partial unique index is the final concurrent-slot
        # guard; the preflight query above remains a fast user-facing check.
        consume_confirmed_action(connection, confirmation_id)
        connection.commit()
    except Exception as exc:
        if is_integrity_error(exc):
            connection.rollback()
            return _result(False, "That provider slot is already booked.", error="booking_conflict")
        raise
    finally:
        connection.close()

    return _result(True, "Booking created successfully.", data={"booking_id": booking_id, "provider_id": provider_id, "service_id": service_id, "area": area, "date": date, "slot": slot, "status": "Pending", "quoted_price_pkr": price})


@traced_tool("cancel_booking")
def cancel_booking(
    booking_id: str,
    customer_id: str,
    confirmed: bool,
    db_path: str | Path | None = None,
    session_id: str = "default",
    confirmation_id: str | None = None,
    auth_user_id: str | None = None,
) -> dict[str, Any]:
    """Cancel an owned booking after confirmation without editing source CSVs."""

    booking_id, customer_id = _clean_text(booking_id), _clean_text(customer_id)
    if not booking_id or not customer_id:
        return _result(False, "Booking ID and customer ID are required.", error="missing_booking_identity")
    if confirmed is not True:
        return _result(False, "Explicit cancellation confirmation is required.", error="confirmation_required")
    datasets = load_clean_datasets()
    connection = _open_database(db_path)
    try:
        denied = _authorize_customer(connection, customer_id, auth_user_id)
        if denied:
            return denied
        booking = _find_booking(connection, datasets, booking_id)
        if booking is None:
            return _result(False, "The booking was not found.", error="unknown_booking")
        if not _booking_customer_exists(datasets, str(booking["customer_id"]), connection):
            return _result(False, "This historical booking has no current customer profile and is read-only.", error="historical_booking_read_only")
        if booking["customer_id"] != customer_id:
            return _result(False, "The booking does not belong to this customer.", error="ownership_verification_failed")
        status = _current_status(connection, booking)
        if status == "Cancelled":
            return _result(False, "The booking is already cancelled.", error="already_cancelled")
        if status not in {"Pending", "In Progress"}:
            return _result(False, "Only pending or in-progress bookings can be cancelled.", error="status_not_cancellable")
        confirmation_payload = {"booking_id": booking_id, "customer_id": customer_id}
        if confirmation_id is None or not validate_confirmed_action(connection, session_id, confirmation_id, "cancel_booking", confirmation_payload):
            return _result(False, "A matching, immediately preceding explicit cancellation confirmation is required.", error="confirmation_required")
        app_booking = connection.execute("SELECT booking_id FROM app_bookings WHERE booking_id = ?", (booking_id,)).fetchone()
        if not app_booking:
            return _result(False, "Historical source bookings cannot be mutated from the customer portal.", error="historical_booking_read_only")
        connection.execute("UPDATE app_bookings SET status = 'Cancelled' WHERE booking_id = ?", (booking_id,))
        if connection.backend == "postgres" and not connection.execute(
            "SELECT 1 FROM information_schema.columns WHERE table_schema = current_schema() "
            "AND table_name = 'booking_status_overrides' AND column_name = 'rejection_reason'"
        ).fetchone():
            connection.execute(
                "INSERT INTO booking_status_overrides (booking_id, status, updated_at) VALUES (?, 'Cancelled', ?) "
                "ON CONFLICT(booking_id) DO UPDATE SET status = excluded.status, updated_at = excluded.updated_at",
                (booking_id, datetime.now().isoformat(timespec="seconds")),
            )
        else:
            connection.execute(
                "INSERT INTO booking_status_overrides (booking_id, status, rejection_reason, updated_at) VALUES (?, 'Cancelled', NULL, ?) "
                "ON CONFLICT(booking_id) DO UPDATE SET status = excluded.status, rejection_reason = NULL, updated_at = excluded.updated_at",
                (booking_id, datetime.now().isoformat(timespec="seconds")),
            )
        consume_confirmed_action(connection, confirmation_id)
        connection.commit()
    finally:
        connection.close()
    return _result(True, "Booking cancelled successfully.", data={"booking_id": booking_id, "status": "Cancelled"})


def retrieve_booking_history(customer_id: str, db_path: str | Path | None = None, auth_user_id: str | None = None) -> dict[str, Any]:
    """Return owned history, keeping source records separate from app records."""

    customer_id = _clean_text(customer_id)
    if not customer_id:
        return _result(False, "Customer ID is required.", error="missing_customer")
    datasets = load_clean_datasets()
    connection = _open_database(db_path)
    try:
        denied = _authorize_customer(connection, customer_id, auth_user_id)
        if denied:
            return denied
        if not _customer_exists(datasets, customer_id, connection):
            return _result(False, "The customer was not found in the supplied or registered customer records.", error="unknown_customer")
        app_rows = connection.execute(
            "SELECT booking_id, customer_id, provider_id, service_id, area, scheduled_date, slot, status, quoted_price_pkr, booked_at, channel FROM app_bookings WHERE customer_id = ? ORDER BY booked_at DESC",
            (customer_id,),
        ).fetchall()
        source_rows = datasets["bookings"][datasets["bookings"]["customer_id"] == customer_id]
        app_bookings = []
        for row in app_rows:
            booking = {**dict(row), "origin": "app_created"}
            booking["status"] = _current_status(connection, booking)
            booking["rejection_reason"] = _current_rejection_reason(connection, booking)
            app_bookings.append(booking)
        source_bookings = []
        for _, row in source_rows.iterrows():
            booking = _source_booking(datasets, row["booking_id"])
            booking["origin"] = "source_historical"
            booking["status"] = _current_status(connection, booking)
            booking["rejection_reason"] = _current_rejection_reason(connection, booking)
            source_bookings.append(booking)
    finally:
        connection.close()

    return _result(
        True,
        "Booking history retrieved.",
        data={
            "customer_id": customer_id,
            "app_bookings": app_bookings,
            "source_bookings": source_bookings,
            "total": len(app_bookings) + len(source_bookings),
        },
    )


def retrieve_simulated_payments(customer_id: str, db_path: str | Path | None = None, auth_user_id: str | None = None) -> dict[str, Any]:
    """Return only simulated payments belonging to the requesting customer."""

    customer_id = _clean_text(customer_id)
    datasets = load_clean_datasets()
    connection = _open_database(db_path)
    try:
        denied = _authorize_customer(connection, customer_id, auth_user_id)
        if denied:
            return denied
        if not customer_id or not _customer_exists(datasets, customer_id, connection):
            return _result(False, "The customer was not found in the supplied or registered customer records.", error="unknown_customer")
        rows = connection.execute(
            "SELECT payment_id, booking_id, amount_pkr, method, paid_at FROM simulated_payments WHERE customer_id = ? ORDER BY paid_at DESC",
            (customer_id,),
        ).fetchall()
    finally:
        connection.close()
    return _result(True, "Simulated payment history retrieved.", data={"payments": [dict(row) for row in rows]})


def save_session_context(session_id: str, context: dict[str, Any], db_path: str | Path | None = None, auth_user_id: str | None = None) -> dict[str, Any]:
    """Persist only allow-listed, non-sensitive conversation context."""

    session_id = _clean_text(session_id)
    if not session_id:
        return _result(False, "Session ID is required.", error="missing_session")
    if not isinstance(context, dict):
        return _result(False, "Session context must be a mapping.", error="invalid_context")

    allowed = {"area", "preferred_language"}
    safe_context = {
        key: _clean_text(value)
        for key, value in context.items()
        if key in allowed and value is not None and _clean_text(value)
    }
    connection = _open_database(db_path)
    try:
        if connection.backend == "postgres":
            if not valid_user_id(auth_user_id):
                return _result(False, "A verified authenticated session is required.", error="authorization_required")
        existing = connection.execute(
            "SELECT area, preferred_language FROM session_context WHERE session_id = ?", (session_id,)
        ).fetchone()
        area = safe_context.get("area", existing["area"] if existing else None)
        preferred_language = safe_context.get(
            "preferred_language", existing["preferred_language"] if existing else None
        )
        if connection.backend == "postgres":
            connection.execute(
            """INSERT INTO session_context (session_id, auth_user_id, area, preferred_language, updated_at)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(session_id) DO UPDATE SET
                 area = excluded.area,
                 preferred_language = excluded.preferred_language,
                 auth_user_id = excluded.auth_user_id,
                 updated_at = excluded.updated_at""",
            (session_id, auth_user_id, area, preferred_language, datetime.now().isoformat(timespec="seconds")))
        else:
            connection.execute(
                """INSERT INTO session_context (session_id, area, preferred_language, updated_at)
                   VALUES (?, ?, ?, ?)
                   ON CONFLICT(session_id) DO UPDATE SET
                     area = excluded.area,
                     preferred_language = excluded.preferred_language,
                     updated_at = excluded.updated_at""",
                (session_id, area, preferred_language, datetime.now().isoformat(timespec="seconds")))
        connection.commit()
    finally:
        connection.close()
    return _result(True, "Safe session context saved.", data={"session_id": session_id, "context": {key: value for key, value in {"area": area, "preferred_language": preferred_language}.items() if value is not None}})


def retrieve_session_context(session_id: str, db_path: str | Path | None = None, auth_user_id: str | None = None) -> dict[str, Any]:
    """Retrieve the allow-listed context for one session."""

    session_id = _clean_text(session_id)
    if not session_id:
        return _result(False, "Session ID is required.", error="missing_session")
    connection = _open_database(db_path)
    try:
        if connection.backend == "postgres" and not valid_user_id(auth_user_id):
            return _result(False, "A verified authenticated session is required.", error="authorization_required")
        query = "SELECT area, preferred_language FROM session_context WHERE session_id = ?"
        params = (session_id,)
        if connection.backend == "postgres":
            query += " AND auth_user_id = ?"
            params = (session_id, auth_user_id)
        row = connection.execute(query, params).fetchone()
    finally:
        connection.close()
    context = dict(row) if row else {}
    return _result(True, "Session context retrieved.", data={"session_id": session_id, "context": context})


@traced_tool("retrieve_policy")
def retrieve_policy(query: str) -> dict[str, Any]:
    """Return FAQ lines relevant to a query, or explicitly report no support."""

    query = _normalized(query)
    if not query:
        return _result(False, "A policy question is required.", error="missing_query")
    try:
        faq_text = _cached_faq_text()
    except OSError as exc:
        return _result(False, "The policy FAQ could not be read.", error=f"faq_read_error: {exc}")

    terms = set(query.split())
    stop_words = {
        "what", "when", "how", "is", "are", "the", "a", "an", "do", "does",
        "i", "can", "about", "for", "to", "of", "faq", "specify",
    }
    terms -= stop_words
    lines = [line.strip() for line in faq_text.splitlines() if line.strip()]
    matched = [line for line in lines if line.startswith("-") and any(term in _normalized(line) for term in terms)]
    if not matched:
        return _result(True, "The FAQ does not specify an answer to that question.", data={"answer": "The FAQ does not specify an answer to that question.", "source": "sahulat_policies_faq.md"})
    return _result(True, "Answer found in the Sahulat policy FAQ.", data={"answer": " ".join(matched), "source": "sahulat_policies_faq.md"})


@lru_cache(maxsize=1)
def _cached_faq_text() -> str:
    return FAQ_PATH.read_text(encoding="utf-8")


@traced_tool("simulate_wallet_charge")
def simulate_wallet_charge(
    booking_id: str,
    customer_id: str,
    amount_pkr: int,
    confirmed: bool,
    session_id: str = "default",
    session_spend_limit_pkr: int | None = None,
    db_path: str | Path | None = None,
    method: str = "Sahulat Wallet",
    confirmation_id: str | None = None,
    auth_user_id: str | None = None,
) -> dict[str, Any]:
    """Record a simulated wallet charge after all independent checks pass."""

    booking_id, customer_id, session_id, method = map(_clean_text, [booking_id, customer_id, session_id, method])
    if not booking_id or not customer_id or not session_id:
        return _result(False, "Booking ID, customer ID, and session ID are required.", error="missing_payment_field")
    if confirmed is not True:
        return _result(False, "Explicit payment confirmation is required.", error="confirmation_required")
    try:
        amount = int(amount_pkr)
        limit = configured_session_spend_limit() if session_spend_limit_pkr is None else int(session_spend_limit_pkr)
    except (TypeError, ValueError):
        return _result(False, "Amount and spending limit must be whole-number PKR amounts.", error="invalid_amount")
    if amount <= 0 or limit <= 0:
        return _result(False, "Amount and spending limit must be positive.", error="invalid_amount")

    datasets = load_clean_datasets()
    connection = _open_database(db_path)
    try:
        denied = _authorize_customer(connection, customer_id, auth_user_id)
        if denied:
            return denied
        booking = _find_booking(connection, datasets, booking_id)
        if booking is None:
            return _result(False, "The booking was not found.", error="unknown_booking")
        if not _booking_customer_exists(datasets, str(booking["customer_id"]), connection):
            return _result(False, "This historical booking has no current customer profile and cannot authorize a payment.", error="historical_booking_read_only")
        if booking["customer_id"] != customer_id:
            return _result(False, "The booking does not belong to this customer.", error="ownership_verification_failed")
        current_status = _current_status(connection, booking)
        if current_status in {"Cancelled", "Rejected"}:
            return _result(False, f"A {current_status.lower()} booking cannot be charged.", error="booking_not_chargeable")
        if amount > int(booking["quoted_price_pkr"]):
            return _result(False, "The simulated charge cannot exceed the confirmed quote.", error="amount_above_quote")
        existing = connection.execute("SELECT 1 FROM simulated_payments WHERE booking_id = ?", (booking_id,)).fetchone()
        if existing:
            return _result(False, "This booking already has a simulated payment.", error="duplicate_payment")
        confirmation_payload = {
            "booking_id": booking_id,
            "customer_id": customer_id,
            "amount_pkr": amount,
            "method": method,
        }
        if confirmation_id is None or not validate_confirmed_action(connection, session_id, confirmation_id, "simulate_wallet_charge", confirmation_payload):
            return _result(False, "A matching, immediately preceding explicit payment confirmation is required.", error="confirmation_required")
        connection.execute(
            "INSERT INTO session_spend (session_id, total_spent_pkr) VALUES (?, 0) "
            "ON CONFLICT(session_id) DO NOTHING",
            (session_id,),
        )
        spend_sql = "SELECT total_spent_pkr FROM session_spend WHERE session_id = ?"
        if connection.backend == "postgres":
            spend_sql += " FOR UPDATE"
        spent_row = connection.execute(spend_sql, (session_id,)).fetchone()
        spent = int(spent_row["total_spent_pkr"]) if spent_row else 0
        if spent + amount > limit:
            return _result(False, "The session spending limit would be exceeded.", error="spend_limit_exceeded")
        payment_id = _next_id(connection, "simulated_payments", "TAPP", "payment_id")
        try:
            connection.execute(
                "INSERT INTO simulated_payments (payment_id, booking_id, customer_id, amount_pkr, method, paid_at) VALUES (?, ?, ?, ?, ?, ?)",
                (payment_id, booking_id, customer_id, amount, method, datetime.now().isoformat(timespec="seconds")),
            )
        except Exception as exc:
            if is_integrity_error(exc):
                connection.rollback()
                return _result(False, "This booking already has a simulated payment.", error="duplicate_payment")
            raise
        connection.execute(
            "INSERT INTO session_spend (session_id, total_spent_pkr) VALUES (?, ?) ON CONFLICT(session_id) DO UPDATE SET total_spent_pkr = excluded.total_spent_pkr",
            (session_id, spent + amount),
        )
        consume_confirmed_action(connection, confirmation_id)
        connection.commit()
    finally:
        connection.close()
    return _result(True, "Wallet charge simulated successfully; no real money was moved.", data={"payment_id": payment_id, "booking_id": booking_id, "amount_pkr": amount, "method": method, "simulated": True})

