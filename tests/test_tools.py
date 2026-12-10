import tempfile
import unittest
from pathlib import Path

import pandas as pd

from app.config import DATA_DIR
from app.guardrails import (
    confirm_pending_action,
    prepare_booking_action,
    prepare_cancellation_action,
    prepare_payment_action,
)
from app.tools import (
    cancel_booking,
    check_availability,
    create_booking,
    retrieve_policy,
    retrieve_booking_history,
    retrieve_simulated_payments,
    retrieve_session_context,
    search_providers,
    save_session_context,
    simulate_wallet_charge,
)


class ToolTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.customers = pd.read_csv(DATA_DIR / "customers.csv")
        cls.services = pd.read_csv(DATA_DIR / "services.csv")
        cls.providers = pd.read_csv(DATA_DIR / "providers.csv")
        cls.availability = pd.read_csv(DATA_DIR / "provider_availability.csv")
        cls.customer_id = cls.customers.iloc[0]["customer_id"]
        cls.provider = cls.providers.iloc[0]
        cls.service = cls.services[cls.services["service_id"] == cls.provider["service_id"]].iloc[0]
        cls.area = cls.provider["areas_served"].split(";")[0]
        slot = cls.availability[cls.availability["provider_id"] == cls.provider["provider_id"]].iloc[0]
        cls.date, cls.slot = slot["date"], slot["slot"]

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "test.sqlite3"

    def tearDown(self):
        self.temp_dir.cleanup()

    def _create(self, **overrides):
        values = {
            "customer_id": self.customer_id,
            "provider_id": self.provider["provider_id"],
            "service_id": self.service["service_id"],
            "date": self.date,
            "slot": self.slot,
            "area": self.area,
            "quoted_price_pkr": int(self.service["min_price_pkr"]),
            "confirmed": True,
            "db_path": self.db_path,
        }
        values.update(overrides)
        if values.get("confirmed") is True:
            prepared = prepare_booking_action(
                "test-session", values["customer_id"], values["provider_id"], values["service_id"],
                values["date"], values["slot"], values["area"], values["quoted_price_pkr"], self.db_path,
            )
            confirmation = confirm_pending_action("test-session", prepared["data"]["action_id"], "yes", self.db_path)
            self.assertTrue(confirmation["success"])
            values["session_id"] = "test-session"
            values["confirmation_id"] = prepared["data"]["action_id"]
        return create_booking(**values)

    def test_search_and_availability_use_clean_data(self):
        search = search_providers(self.service["service_name"], self.area)
        self.assertTrue(search["success"])
        self.assertTrue(search["data"]["providers"])
        availability = check_availability(self.provider["provider_id"], self.date)
        self.assertTrue(availability["success"])
        self.assertIn(self.slot, availability["data"]["slots"])

    def test_invalid_search_and_unavailable_slot(self):
        self.assertFalse(search_providers("not-a-service", self.area)["success"])
        result = check_availability(self.provider["provider_id"], "2020-01-01")
        self.assertFalse(result["success"])
        self.assertEqual(result["error"], "no_availability")

    def test_booking_requires_confirmation_and_validates_relationships(self):
        self.assertFalse(self._create(confirmed=False)["success"])
        self.assertEqual(self._create(customer_id="CAPP999999")["error"], "unknown_customer")
        wrong_service = self.services[self.services["service_id"] != self.service["service_id"]].iloc[0]["service_id"]
        result = self._create(service_id=wrong_service)
        self.assertFalse(result["success"])
        self.assertEqual(result["error"], "service_provider_mismatch")

    def test_booking_success_and_conflict(self):
        result = self._create()
        self.assertTrue(result["success"])
        self.assertEqual(result["data"]["status"], "Pending")
        conflict = self._create()
        self.assertFalse(conflict["success"])
        self.assertEqual(conflict["error"], "booking_conflict")

    def test_cancel_checks_ownership_and_confirmation(self):
        booking = self._create()["data"]["booking_id"]
        self.assertFalse(cancel_booking(booking, self.customer_id, False, self.db_path)["success"])
        self.assertEqual(cancel_booking(booking, "C99999", True, self.db_path)["error"], "ownership_verification_failed")
        cancellation = prepare_cancellation_action("test-session", booking, self.customer_id, self.db_path)
        confirm_pending_action("test-session", cancellation["data"]["action_id"], "confirm", self.db_path)
        cancelled = cancel_booking(booking, self.customer_id, True, self.db_path, "test-session", cancellation["data"]["action_id"])
        self.assertTrue(cancelled["success"])
        self.assertFalse(cancel_booking(booking, self.customer_id, True, self.db_path)["success"])

    def test_orphaned_historical_booking_cannot_cancel_or_charge(self):
        from app.tools import _open_database

        connection = _open_database(self.db_path)
        try:
            connection.execute(
                "INSERT INTO app_bookings (booking_id, customer_id, provider_id, service_id, area, scheduled_date, slot, status, quoted_price_pkr, booked_at, channel) VALUES (?, ?, ?, ?, ?, ?, ?, 'Pending', ?, ?, ?)",
                ("BORPHAN001", "CAPP000004", self.provider["provider_id"], self.service["service_id"], self.area, self.date, self.slot, int(self.service["min_price_pkr"]), "2026-01-01T00:00:00", "historical"),
            )
            connection.commit()
        finally:
            connection.close()
        cancelled = cancel_booking("BORPHAN001", "CAPP000004", True, self.db_path)
        charged = simulate_wallet_charge("BORPHAN001", "CAPP000004", 1, True, db_path=self.db_path)
        self.assertEqual(cancelled["error"], "historical_booking_read_only")
        self.assertEqual(charged["error"], "historical_booking_read_only")

    def test_policy_is_faq_grounded_and_handles_unknown(self):
        policy = retrieve_policy("refund payment method")
        self.assertTrue(policy["success"])
        self.assertIn("original payment method", policy["data"]["answer"])
        unknown = retrieve_policy("does the FAQ specify drone delivery")
        self.assertTrue(unknown["success"])
        self.assertIn("does not specify", unknown["data"]["answer"])

    def test_payment_confirmation_quote_limit_and_session_limit(self):
        booking = self._create(quoted_price_pkr=int(self.service["min_price_pkr"]) + 100)["data"]["booking_id"]
        self.assertFalse(simulate_wallet_charge(booking, self.customer_id, 1, False, db_path=self.db_path)["success"])
        over_quote = simulate_wallet_charge(booking, self.customer_id, int(self.service["max_price_pkr"]) + 1, True, db_path=self.db_path)
        self.assertEqual(over_quote["error"], "amount_above_quote")
        over_limit_action = prepare_payment_action("test-session", booking, self.customer_id, 1_000, db_path=self.db_path)
        confirm_pending_action("test-session", over_limit_action["data"]["action_id"], "yes", self.db_path)
        over_limit = simulate_wallet_charge(booking, self.customer_id, 1_000, True, session_id="test-session", session_spend_limit_pkr=500, db_path=self.db_path, confirmation_id=over_limit_action["data"]["action_id"])
        self.assertEqual(over_limit["error"], "spend_limit_exceeded")
        payment_action = prepare_payment_action("test-session", booking, self.customer_id, int(self.service["min_price_pkr"]) + 100, db_path=self.db_path)
        confirm_pending_action("test-session", payment_action["data"]["action_id"], "yes", self.db_path)
        paid = simulate_wallet_charge(booking, self.customer_id, int(self.service["min_price_pkr"]) + 100, True, session_id="test-session", db_path=self.db_path, confirmation_id=payment_action["data"]["action_id"])
        self.assertTrue(paid["success"])
        self.assertTrue(paid["data"]["simulated"])
        duplicate_action = prepare_payment_action("test-session", booking, self.customer_id, int(self.service["min_price_pkr"]) + 100, db_path=self.db_path)
        confirm_pending_action("test-session", duplicate_action["data"]["action_id"], "yes", self.db_path)
        duplicate = simulate_wallet_charge(booking, self.customer_id, int(self.service["min_price_pkr"]) + 100, True, session_id="test-session", db_path=self.db_path, confirmation_id=duplicate_action["data"]["action_id"])
        self.assertEqual(duplicate["error"], "duplicate_payment")

    def test_booking_payment_and_context_survive_database_reopen(self):
        booking = self._create()["data"]["booking_id"]
        payment_action = prepare_payment_action("test-session", booking, self.customer_id, int(self.service["min_price_pkr"]), db_path=self.db_path)
        confirm_pending_action("test-session", payment_action["data"]["action_id"], "yes", self.db_path)
        payment = simulate_wallet_charge(
            booking,
            self.customer_id,
            int(self.service["min_price_pkr"]),
            True,
            session_id="test-session",
            db_path=self.db_path,
            confirmation_id=payment_action["data"]["action_id"],
        )
        self.assertTrue(payment["success"])

        saved_context = save_session_context(
            "session-restart-test",
            {"area": self.area, "preferred_language": "English", "email": "must-not-store"},
            db_path=self.db_path,
        )
        self.assertTrue(saved_context["success"])

        # Each public call opens and closes the SQLite connection. These reads
        # therefore verify persistence across a close/reopen boundary.
        history = retrieve_booking_history(self.customer_id, db_path=self.db_path)
        self.assertTrue(history["success"])
        self.assertEqual(history["data"]["app_bookings"][0]["booking_id"], booking)
        self.assertEqual(history["data"]["app_bookings"][0]["origin"], "app_created")

        payments = retrieve_simulated_payments(self.customer_id, db_path=self.db_path)
        self.assertEqual(payments["data"]["payments"][0]["payment_id"], payment["data"]["payment_id"])

        context = retrieve_session_context("session-restart-test", db_path=self.db_path)
        self.assertEqual(context["data"]["context"], {"area": self.area, "preferred_language": "English"})
        self.assertNotIn("email", context["data"]["context"])

    def test_history_rejects_unknown_customer(self):
        result = retrieve_booking_history("C99999", db_path=self.db_path)
        self.assertFalse(result["success"])
        self.assertEqual(result["error"], "unknown_customer")


if __name__ == "__main__":
    unittest.main()

