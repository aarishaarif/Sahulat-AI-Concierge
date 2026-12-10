"""Backend identity and role checks for privileged database operations."""

from __future__ import annotations

import re
import uuid
from typing import Any

from app.database import DatabaseConnection, DatabaseConfigurationError


class AuthorizationError(RuntimeError):
    """Raised when an authenticated identity cannot perform an operation."""


def valid_user_id(value: str | None) -> bool:
    try:
        uuid.UUID(str(value))
        return True
    except (TypeError, ValueError, AttributeError):
        return False


def _auth_schema_available(connection: DatabaseConnection) -> bool:
    if connection.backend == "sqlite":
        return False
    row = connection.execute(
        "SELECT 1 FROM information_schema.columns WHERE table_schema = current_schema() "
        "AND table_name = 'app_customers' AND column_name = 'auth_user_id'"
    ).fetchone()
    return bool(row)


def customer_for_user(connection: DatabaseConnection, user_id: str | None) -> dict[str, Any] | None:
    if not valid_user_id(user_id) or not _auth_schema_available(connection):
        return None
    row = connection.execute(
        "SELECT customer_id, full_name, email, area, preferred_language FROM app_customers WHERE auth_user_id = ?",
        (str(user_id),),
    ).fetchone()
    if not row:
        row = connection.execute(
            "SELECT customer_id, full_name, email, area, preferred_language FROM reference_customers WHERE auth_user_id = ?",
            (str(user_id),),
        ).fetchone()
    return dict(row) if row else None


def require_customer(connection: DatabaseConnection, user_id: str | None, customer_id: str) -> dict[str, Any]:
    """Require a verified UUID/customer mapping for PostgreSQL operations."""

    if connection.backend == "sqlite":
        return {"customer_id": customer_id, "auth_user_id": user_id}
    if not valid_user_id(user_id):
        raise AuthorizationError("A verified authenticated session is required.")
    customer = customer_for_user(connection, user_id)
    if not customer or customer["customer_id"] != str(customer_id).strip():
        raise AuthorizationError("This account is not authorized to access that customer record.")
    return customer


def role_for_user(connection: DatabaseConnection, user_id: str | None) -> str | None:
    if connection.backend == "sqlite" or not valid_user_id(user_id):
        return None
    if not _auth_schema_available(connection):
        return None
    row = connection.execute(
        "SELECT role FROM app_user_roles WHERE user_id = ? ORDER BY CASE role WHEN 'admin' THEN 1 WHEN 'provider' THEN 2 ELSE 3 END LIMIT 1",
        (str(user_id),),
    ).fetchone()
    return str(row["role"]) if row else None


def link_new_customer(connection: DatabaseConnection, user_id: str, customer_id: str) -> None:
    if connection.backend == "sqlite":
        return
    if not valid_user_id(user_id):
        raise AuthorizationError("Supabase Auth did not return a valid user UUID.")
    if not _auth_schema_available(connection):
        raise DatabaseConfigurationError("Apply the authentication migration before creating customer profiles.")
    connection.execute(
        "UPDATE app_customers SET auth_user_id = ?, auth_linked_at = now() WHERE customer_id = ? AND auth_user_id IS NULL",
        (str(user_id), str(customer_id)),
    )
    row = connection.execute("SELECT auth_user_id FROM app_customers WHERE customer_id = ?", (str(customer_id),)).fetchone()
    if not row or str(row["auth_user_id"]) != str(user_id):
        raise AuthorizationError("The customer profile could not be linked safely.")


def assign_customer_role(connection: DatabaseConnection, user_id: str) -> None:
    if connection.backend == "postgres":
        if not valid_user_id(user_id):
            raise AuthorizationError("Supabase Auth did not return a valid user UUID.")
        connection.execute(
            "INSERT INTO app_user_roles(user_id, role, granted_by) VALUES (?, 'customer', ?) ON CONFLICT (user_id, role) DO NOTHING",
            (str(user_id), str(user_id)),
        )


def save_pending_registration(connection: DatabaseConnection, user_id: str, profile: dict[str, Any]) -> None:
    if connection.backend != "postgres" or not valid_user_id(user_id):
        return
    connection.execute(
        """INSERT INTO pending_customer_registrations
           (auth_user_id, email, full_name, phone, area, preferred_language, status, created_at, expires_at)
           VALUES (?, ?, ?, ?, ?, ?, 'pending', now(), now() + interval '48 hours')
           ON CONFLICT (auth_user_id) DO UPDATE SET
             email = excluded.email, full_name = excluded.full_name, phone = excluded.phone,
             area = excluded.area, preferred_language = excluded.preferred_language,
             status = 'pending', created_at = now(), expires_at = now() + interval '48 hours', completed_at = NULL""",
        (str(user_id), profile["email"].strip().lower(), profile["full_name"].strip(), profile.get("phone") or None, profile["area"].strip(), profile.get("preferred_language", "English")),
    )
    connection.commit()


def pending_registration_for_user(connection: DatabaseConnection, user_id: str | None) -> dict[str, Any] | None:
    if connection.backend != "postgres" or not valid_user_id(user_id):
        return None
    row = connection.execute(
        "SELECT auth_user_id, email, full_name, phone, area, preferred_language FROM pending_customer_registrations WHERE auth_user_id = ? AND status = 'pending' AND expires_at > now()",
        (str(user_id),),
    ).fetchone()
    return dict(row) if row else None


def complete_pending_registration(connection: DatabaseConnection, user_id: str) -> None:
    if connection.backend == "postgres":
        connection.execute(
            "UPDATE pending_customer_registrations SET status = 'completed', completed_at = now() WHERE auth_user_id = ? AND status = 'pending'",
            (str(user_id),),
        )
        connection.commit()


def link_existing_customer_by_verified_email(connection: DatabaseConnection, user_id: str, customer_id: str, verified_email: str, email_confirmed: bool) -> None:
    """Link an existing row only after Auth confirms the same email address."""

    if not email_confirmed or not verified_email or connection.backend == "sqlite":
        raise AuthorizationError("Existing customer linking requires a verified Supabase email.")
    if not valid_user_id(user_id) or not _auth_schema_available(connection):
        raise AuthorizationError("Authentication profile linking is not available yet.")
    row = connection.execute(
        "SELECT email, auth_user_id, 'app' AS source FROM app_customers WHERE customer_id = ? "
        "UNION ALL SELECT email, auth_user_id, 'reference' AS source FROM reference_customers WHERE customer_id = ?",
        (str(customer_id).strip(), str(customer_id).strip()),
    ).fetchone()
    if not row or not row["email"] or str(row["email"]).strip().lower() != verified_email.strip().lower():
        raise AuthorizationError("The verified email does not match the existing customer record.")
    if row["auth_user_id"] and str(row["auth_user_id"]) != str(user_id):
        raise AuthorizationError("This customer record is already linked to another account.")
    table = "app_customers" if row["source"] == "app" else "reference_customers"
    connection.execute(f"UPDATE {table} SET auth_user_id = ?, auth_linked_at = now() WHERE customer_id = ? AND auth_user_id IS NULL", (str(user_id), str(customer_id).strip()))
    connection.commit()
