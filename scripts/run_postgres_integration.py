"""Run isolated PostgreSQL integration and concurrency checks.

The runner creates a temporary schema, applies the reviewed schema there,
exercises the existing tools against it, and drops only that temporary schema.
It never uses or modifies the public application tables.
"""

from __future__ import annotations

import json
import os
import sys
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import DATA_DIR
from app.authz import complete_pending_registration, save_pending_registration
from app.admin import STATUS_COMPLETED, STATUS_CONFIRMED, STATUS_REJECTED, booking_rows, mutate_booking_status
from app.database import close_database_pools, open_database
from app.guardrails import (confirm_pending_action, prepare_booking_action,
                            prepare_cancellation_action, prepare_payment_action)
from app.tools import (cancel_booking, create_booking, register_customer,
                       retrieve_booking_history, retrieve_session_context, save_session_context,
                       simulate_wallet_charge, validate_customer_id)


ROOT = Path(__file__).resolve().parents[1]


def _load_dotenv() -> None:
    try:
        from dotenv import load_dotenv
        load_dotenv(dotenv_path=ROOT / ".env")
    except ImportError:
        pass


def _schema_url(base_url: str, schema: str) -> str:
    parsed = urlparse(base_url)
    query = parse_qs(parsed.query, keep_blank_values=True)
    query["options"] = [f"-csearch_path={schema}"]
    return urlunparse(parsed._replace(query=urlencode(query, doseq=True)))


def _migration_sql() -> list[str]:
    paths = sorted((ROOT / "supabase" / "migrations").glob("*.sql"))
    return [path.read_text(encoding="utf-8") for path in paths]


def _assert(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def main() -> int:
    _load_dotenv()
    base_url = os.getenv("DATABASE_URL", "").strip()
    if not base_url:
        print(json.dumps({"status": "skipped", "reason": "DATABASE_URL missing"}))
        return 0
    schema = f"chunk4_test_{uuid.uuid4().hex[:12]}"
    isolated_url = _schema_url(base_url, schema)
    admin = open_database(base_url)
    checks: dict[str, str] = {}
    try:
        public_before = {
            table: admin.execute(f'select count(*) as n from public."{table}"').fetchone()["n"]
            for table in ("app_customers", "app_bookings", "simulated_payments", "pending_actions")
        }
        # The public schema may contain migrated production records. Snapshot
        # counts and require exact preservation rather than requiring emptiness.
        admin.execute(f'CREATE SCHEMA "{schema}"')
        admin.commit()
        isolated = open_database(isolated_url)
        try:
            isolated_schema = isolated.execute("SELECT current_schema() AS schema_name").fetchone()["schema_name"]
            _assert(str(isolated_schema) == schema, "isolated connection search_path")
            for sql in _migration_sql():
                isolated.raw_connection.execute(sql)
            isolated.commit()
        finally:
            isolated.close()

        customers = pd.read_csv(DATA_DIR / "customers.csv")
        providers = pd.read_csv(DATA_DIR / "providers.csv")
        services = pd.read_csv(DATA_DIR / "services.csv")
        availability = pd.read_csv(DATA_DIR / "provider_availability.csv")
        source_bookings = pd.read_csv(DATA_DIR / "bookings.csv")
        customer_id = str(customers.iloc[0]["customer_id"])
        provider = providers.iloc[0]
        service = services[services.service_id == provider.service_id].iloc[0]
        slot_row = availability[availability.provider_id == provider.provider_id].iloc[0]
        date, slot, area = str(slot_row.date), str(slot_row.slot), str(provider.areas_served).split(";")[0]
        source_active_slots = {
            (str(row.scheduled_for)[:10], str(row.scheduled_for)[11:16])
            for _, row in source_bookings.iterrows()
            if str(row.status) != "Cancelled"
        }

        def fresh_slot(excluded: set[tuple[str, str]]):
            candidates = availability[
                (availability.provider_id == provider.provider_id)
                & ~availability.apply(lambda row: (str(row.date), str(row.slot)) in (source_active_slots | excluded), axis=1)
            ]
            return candidates.iloc[0]
        unique = uuid.uuid4().hex[:10]
        auth_user_id = str(uuid.uuid4())

        registration_profile = {"full_name": "PG Integration Customer", "area": area, "email": f"pg-{unique}@example.test", "phone": "", "preferred_language": "English"}
        intent_db = open_database(isolated_url)
        try:
            save_pending_registration(intent_db, auth_user_id, registration_profile)
        finally:
            intent_db.close()
        registered = register_customer(**registration_profile, db_path=isolated_url, auth_user_id=auth_user_id)
        _assert(registered["success"], "customer registration")
        app_customer_id = registered["data"]["customer_id"]
        complete_db = open_database(isolated_url)
        try:
            complete_pending_registration(complete_db, auth_user_id)
            role_count = complete_db.execute("SELECT COUNT(*) AS n FROM app_user_roles WHERE user_id = ? AND role = 'customer'", (auth_user_id,)).fetchone()["n"]
            profile_count = complete_db.execute("SELECT COUNT(*) AS n FROM app_customers WHERE auth_user_id = ?", (auth_user_id,)).fetchone()["n"]
        finally:
            complete_db.close()
        _assert(profile_count == 1 and role_count == 1, "profile and customer role linking")
        repeated = register_customer(**registration_profile, db_path=isolated_url, auth_user_id=auth_user_id)
        _assert(not repeated["success"], "idempotent duplicate profile prevention")
        _assert(validate_customer_id(app_customer_id, isolated_url)["success"], "registered customer lookup")
        invalid_customer_booking = create_booking(
            "CAPP999999", provider.provider_id, service.service_id, date, slot, area,
            int(service.min_price_pkr), True, isolated_url, session_id="invalid-customer",
            auth_user_id=auth_user_id,
        )
        _assert(not invalid_customer_booking["success"], "new booking requires a valid customer")
        checks["registration_and_lookup"] = "passed"

        def prepare(session_id: str, booking_date: str = date, booking_slot: str = slot):
            pending = prepare_booking_action(session_id, app_customer_id, provider.provider_id, service.service_id, booking_date, booking_slot, area, int(service.min_price_pkr), isolated_url, auth_user_id)
            _assert(pending["success"], "booking preparation")
            confirmed = confirm_pending_action(session_id, pending["data"]["action_id"], "confirm", isolated_url, auth_user_id)
            _assert(confirmed["success"], "booking confirmation")
            return pending["data"]["action_id"]

        action_id = prepare("pg-booking")
        booking = create_booking(app_customer_id, provider.provider_id, service.service_id, date, slot, area, int(service.min_price_pkr), True, isolated_url, session_id="pg-booking", confirmation_id=action_id, auth_user_id=auth_user_id)
        _assert(booking["success"], "confirmed booking")
        checks["booking_and_confirmation"] = "passed"

        duplicate = create_booking(app_customer_id, provider.provider_id, service.service_id, date, slot, area, int(service.min_price_pkr), True, isolated_url, session_id="pg-booking-duplicate", confirmation_id=None)
        _assert(not duplicate["success"], "duplicate booking rejection")
        checks["booking_conflict"] = "passed"

        payment_action = prepare_payment_action("pg-payment", booking["data"]["booking_id"], app_customer_id, int(service.min_price_pkr), db_path=isolated_url, auth_user_id=auth_user_id)
        _assert(payment_action["success"], "payment preparation")
        _assert(confirm_pending_action("pg-payment", payment_action["data"]["action_id"], "confirm", isolated_url, auth_user_id)["success"], "payment confirmation")
        paid = simulate_wallet_charge(booking["data"]["booking_id"], app_customer_id, int(service.min_price_pkr), True, session_id="pg-payment", db_path=isolated_url, confirmation_id=payment_action["data"]["action_id"], auth_user_id=auth_user_id)
        _assert(paid["success"], "payment")
        checks["payment_and_spend"] = "passed"
        duplicate_payment = simulate_wallet_charge(booking["data"]["booking_id"], app_customer_id, int(service.min_price_pkr), True, session_id="pg-payment-duplicate", db_path=isolated_url, confirmation_id=payment_action["data"]["action_id"], auth_user_id=auth_user_id)
        _assert(not duplicate_payment["success"], "duplicate payment rejection")
        checks["duplicate_payment"] = "passed"

        cancellation = prepare_cancellation_action("pg-cancel", booking["data"]["booking_id"], app_customer_id, isolated_url, auth_user_id)
        _assert(cancellation["success"], "cancellation preparation")
        _assert(confirm_pending_action("pg-cancel", cancellation["data"]["action_id"], "confirm", isolated_url, auth_user_id)["success"], "cancellation confirmation")
        cancelled = cancel_booking(booking["data"]["booking_id"], app_customer_id, True, isolated_url, session_id="pg-cancel", confirmation_id=cancellation["data"]["action_id"], auth_user_id=auth_user_id)
        _assert(cancelled["success"], "booking cancellation")
        replacement_action = prepare("pg-cancel-release", date, slot)
        replacement = create_booking(app_customer_id, provider.provider_id, service.service_id, date, slot, area, int(service.min_price_pkr), True, isolated_url, session_id="pg-cancel-release", confirmation_id=replacement_action, auth_user_id=auth_user_id)
        _assert(replacement["success"], "cancelled slot release")
        checks["booking_cancellation"] = "passed"
        checks["cancelled_slot_release"] = "passed"

        # Exercise the admin lifecycle on a separate slot, including the
        # database-backed role check, row locking, audit persistence, and the
        # customer-visible final state.
        lifecycle_slot = fresh_slot({(date, slot)})
        lifecycle_date, lifecycle_time = str(lifecycle_slot.date), str(lifecycle_slot.slot)
        lifecycle_action = prepare("pg-admin-lifecycle", lifecycle_date, lifecycle_time)
        lifecycle_booking = create_booking(app_customer_id, provider.provider_id, service.service_id, lifecycle_date, lifecycle_time, area, int(service.min_price_pkr), True, isolated_url, session_id="pg-admin-lifecycle", confirmation_id=lifecycle_action, auth_user_id=auth_user_id)
        _assert(lifecycle_booking["success"], "admin lifecycle booking creation")
        admin_user_id = str(uuid.uuid4())
        lifecycle_db = open_database(isolated_url)
        try:
            lifecycle_db.execute("INSERT INTO app_user_roles(user_id, role, granted_by) VALUES (?, 'admin', ?)", (admin_user_id, admin_user_id))
            lifecycle_db.commit()
            booking_id = lifecycle_booking["data"]["booking_id"]
            accepted = mutate_booking_status(lifecycle_db, admin_user_id, booking_id, STATUS_CONFIRMED, confirmed=True)
            _assert(accepted["success"], "admin accepts pending booking")
            completed = mutate_booking_status(lifecycle_db, admin_user_id, booking_id, STATUS_COMPLETED, confirmed=True)
            _assert(completed["success"], "admin completes confirmed booking")
            audit_count = lifecycle_db.execute("SELECT COUNT(*) AS n FROM booking_admin_audit_logs WHERE booking_id = ? AND operation_result = 'success'", (booking_id,)).fetchone()["n"]
            _assert(audit_count == 2, "admin booking audit records")
        finally:
            lifecycle_db.close()
        checks["admin_lifecycle_and_audit"] = "passed"
        customer_history = retrieve_booking_history(app_customer_id, isolated_url, auth_user_id)
        lifecycle_history = next(item for item in customer_history["data"]["app_bookings"] if item["booking_id"] == booking_id)
        _assert(lifecycle_history["status"] == STATUS_COMPLETED, "customer sees completed admin status")
        checks["customer_status_refresh"] = "passed"

        rejection_slot = fresh_slot({(date, slot), (lifecycle_date, lifecycle_time)})
        rejection_date, rejection_time = str(rejection_slot.date), str(rejection_slot.slot)
        rejection_action = prepare("pg-admin-rejection", rejection_date, rejection_time)
        rejection_booking = create_booking(app_customer_id, provider.provider_id, service.service_id, rejection_date, rejection_time, area, int(service.min_price_pkr), True, isolated_url, session_id="pg-admin-rejection", confirmation_id=rejection_action, auth_user_id=auth_user_id)
        _assert(rejection_booking["success"], "rejection booking creation")
        rejection_id = rejection_booking["data"]["booking_id"]
        rejection_db = open_database(isolated_url)
        try:
            unauthorized = mutate_booking_status(rejection_db, auth_user_id, rejection_id, STATUS_CONFIRMED, confirmed=True)
            _assert(not unauthorized["success"] and unauthorized["error"] == "authorization_required", "customer cannot administer booking")
            rejected = mutate_booking_status(rejection_db, admin_user_id, rejection_id, STATUS_REJECTED, confirmed=True, reason="Provider capacity changed")
            _assert(rejected["success"], "admin rejects pending booking")
        finally:
            rejection_db.close()
        rejected_history = retrieve_booking_history(app_customer_id, isolated_url, auth_user_id)
        rejected_row = next(item for item in rejected_history["data"]["app_bookings"] if item["booking_id"] == rejection_id)
        _assert(rejected_row["status"] == STATUS_REJECTED and rejected_row["rejection_reason"] == "Provider capacity changed", "customer sees rejection reason")
        replacement_rejection_action = prepare("pg-rejected-release", rejection_date, rejection_time)
        replacement_rejection = create_booking(app_customer_id, provider.provider_id, service.service_id, rejection_date, rejection_time, area, int(service.min_price_pkr), True, isolated_url, session_id="pg-rejected-release", confirmation_id=replacement_rejection_action, auth_user_id=auth_user_id)
        _assert(replacement_rejection["success"], f"rejected slot release result={replacement_rejection}")
        checks["admin_rejection_customer_reason_and_unauthorized_block"] = "passed"
        checks["rejected_slot_release"] = "passed"

        orphan_booking_id = "BORPHAN0001"
        orphan_db = open_database(isolated_url)
        try:
            orphan_db.execute(
                "INSERT INTO app_bookings (booking_id, customer_id, provider_id, service_id, area, scheduled_date, slot, status, quoted_price_pkr, booked_at, channel) VALUES (?, ?, ?, ?, ?, ?, ?, 'Rejected', ?, now(), 'historical-test')",
                (orphan_booking_id, "CAPP-MISSING", provider.provider_id, service.service_id, area, lifecycle_date, lifecycle_time, int(service.min_price_pkr)),
            )
            orphan_db.commit()
            orphan_mutation = mutate_booking_status(orphan_db, admin_user_id, orphan_booking_id, STATUS_CONFIRMED, confirmed=True)
        finally:
            orphan_db.close()
        _assert(not orphan_mutation["success"] and orphan_mutation["error"] == "historical_booking_read_only", "orphaned booking is read-only")
        orphan_view_db = open_database(isolated_url)
        try:
            orphan_view = booking_rows(orphan_view_db, admin_user_id, orphan_booking_id, "All", 10, 0)
        finally:
            orphan_view_db.close()
        _assert(orphan_view and orphan_view[0]["customer_reference_status"] == "Orphaned historical reference", "orphaned booking is labeled in admin view")
        checks["orphaned_booking_read_only"] = "passed"

        save_session_context("pg-session", {"area": area, "preferred_language": "English"}, isolated_url, auth_user_id)
        _assert(retrieve_session_context("pg-session", isolated_url, auth_user_id)["success"], "session context")
        checks["session_context"] = "passed"

        concurrent_email = f"concurrent-{uuid.uuid4().hex[:10]}@example.test"
        def register_once():
            return register_customer("Concurrent Customer", area, email=concurrent_email, db_path=isolated_url, auth_user_id=str(uuid.uuid4()))["success"]
        with ThreadPoolExecutor(max_workers=2) as pool:
            registration_results = list(pool.map(lambda _: register_once(), range(2)))
        _assert(sum(registration_results) == 1, "concurrent duplicate registration")
        checks["concurrent_registration"] = "passed"

        concurrent_action = prepare_booking_action("pg-confirm-race", app_customer_id, provider.provider_id, service.service_id, date, slot, area, int(service.min_price_pkr), isolated_url, auth_user_id)
        confirmations = []
        with ThreadPoolExecutor(max_workers=2) as pool:
            confirmations = list(pool.map(lambda _: confirm_pending_action("pg-confirm-race", concurrent_action["data"]["action_id"], "confirm", isolated_url, auth_user_id)["success"], range(2)))
        _assert(sum(confirmations) == 1, "single-use confirmation")
        checks["concurrent_confirmation"] = "passed"

        # Use a different slot to test the database-level provider slot guard
        # without touching the already-created booking.
        second_slot = fresh_slot({(date, slot), (lifecycle_date, lifecycle_time), (rejection_date, rejection_time)})
        race_date, race_slot = str(second_slot.date), str(second_slot.slot)
        race_actions = [prepare(f"pg-book-race-{n}", race_date, race_slot) for n in (1, 2)]
        def create_race(item):
            session_id, action_id = item
            return create_booking(app_customer_id, provider.provider_id, service.service_id, race_date, race_slot, area, int(service.min_price_pkr), True, isolated_url, session_id=session_id, confirmation_id=action_id, auth_user_id=auth_user_id)
        with ThreadPoolExecutor(max_workers=2) as pool:
            booking_results = list(pool.map(create_race, [(f"pg-book-race-{n}", race_actions[n - 1]) for n in (1, 2)]))
        _assert(sum(bool(item.get("success")) for item in booking_results) == 1, f"concurrent provider slot booking results={booking_results}")
        checks["concurrent_slot_constraint"] = "passed"
        checks["stale_confirmation_policy"] = "migration script expires pending/confirmed actions and preserves original_status"
        public_after = {
            table: admin.execute(f'select count(*) as n from public."{table}"').fetchone()["n"]
            for table in public_before
        }
        _assert(public_after == public_before, "public application counts changed during isolated test")
        checks["public_isolation"] = "passed"
        print(json.dumps({"status": "passed", "schema": schema, "checks": checks}, indent=2))
        return 0
    except Exception as exc:
        print(json.dumps({"status": "failed", "schema": schema, "error_type": type(exc).__name__, "message": str(exc)[:180]}, indent=2))
        return 1
    finally:
        try:
            admin.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
            admin.commit()
        finally:
            admin.close()
            close_database_pools()


if __name__ == "__main__":
    raise SystemExit(main())
