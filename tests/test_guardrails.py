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
from app.tools import cancel_booking, create_booking, simulate_wallet_charge


class GuardrailTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        customers = pd.read_csv(DATA_DIR / "customers.csv")
        providers = pd.read_csv(DATA_DIR / "providers.csv")
        services = pd.read_csv(DATA_DIR / "services.csv")
        availability = pd.read_csv(DATA_DIR / "provider_availability.csv")
        cls.customer_id = customers.iloc[0]["customer_id"]
        cls.provider = providers.iloc[0]
        cls.service = services[services.service_id == cls.provider.service_id].iloc[0]
        slot = availability[availability.provider_id == cls.provider.provider_id].iloc[0]
        cls.date, cls.slot = slot.date, slot.slot
        cls.area = cls.provider.areas_served.split(";")[0]

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "guardrails.sqlite3"
        self.session_id = "guardrail-test"

    def tearDown(self):
        self.temp_dir.cleanup()

    def _confirmed_booking(self, price=None):
        price = price or int(self.service.min_price_pkr)
        action = prepare_booking_action(self.session_id, self.customer_id, self.provider.provider_id, self.service.service_id, self.date, self.slot, self.area, price, self.db_path)
        self.assertTrue(confirm_pending_action(self.session_id, action["data"]["action_id"], "yes", self.db_path)["success"])
        return create_booking(self.customer_id, self.provider.provider_id, self.service.service_id, self.date, self.slot, self.area, price, True, self.db_path, session_id=self.session_id, confirmation_id=action["data"]["action_id"])

    def test_booking_summary_and_confirmation_are_required(self):
        no_confirmation = create_booking(self.customer_id, self.provider.provider_id, self.service.service_id, self.date, self.slot, self.area, int(self.service.min_price_pkr), True, self.db_path)
        self.assertEqual(no_confirmation["error"], "confirmation_required")
        action = prepare_booking_action(self.session_id, self.customer_id, self.provider.provider_id, self.service.service_id, self.date, self.slot, self.area, int(self.service.min_price_pkr), self.db_path)
        summary = action["data"]["summary"]
        for expected in [self.service.service_id, self.provider.provider_id, self.date, self.slot, self.area, str(int(self.service.min_price_pkr))]:
            self.assertIn(expected, summary)

    def test_confirmation_cannot_be_reused_for_changed_booking(self):
        price = int(self.service.min_price_pkr)
        action = prepare_booking_action(self.session_id, self.customer_id, self.provider.provider_id, self.service.service_id, self.date, self.slot, self.area, price, self.db_path)
        confirm_pending_action(self.session_id, action["data"]["action_id"], "confirm", self.db_path)
        changed = create_booking(self.customer_id, self.provider.provider_id, self.service.service_id, self.date, self.slot, self.area, price + 1, True, self.db_path, session_id=self.session_id, confirmation_id=action["data"]["action_id"])
        self.assertEqual(changed["error"], "confirmation_required")

    def test_payment_summary_confirmation_and_limit(self):
        booking = self._confirmed_booking(price=int(self.service.min_price_pkr) + 100)
        booking_id = booking["data"]["booking_id"]
        no_confirmation = simulate_wallet_charge(booking_id, self.customer_id, int(self.service.min_price_pkr), True, session_id=self.session_id, session_spend_limit_pkr=500, db_path=self.db_path)
        self.assertEqual(no_confirmation["error"], "confirmation_required")
        action = prepare_payment_action(self.session_id, booking_id, self.customer_id, 1_000, db_path=self.db_path)
        self.assertIn("PKR 1000", action["data"]["summary"])
        confirm_pending_action(self.session_id, action["data"]["action_id"], "yes", self.db_path)
        over_limit = simulate_wallet_charge(booking_id, self.customer_id, 1_000, True, session_id=self.session_id, session_spend_limit_pkr=500, db_path=self.db_path, confirmation_id=action["data"]["action_id"])
        self.assertEqual(over_limit["error"], "spend_limit_exceeded")

    def test_cancellation_requires_ownership_and_confirmation(self):
        booking = self._confirmed_booking()
        booking_id = booking["data"]["booking_id"]
        wrong_customer = prepare_cancellation_action(self.session_id, booking_id, "C00002", self.db_path)
        confirm_pending_action(self.session_id, wrong_customer["data"]["action_id"], "yes", self.db_path)
        denied = cancel_booking(booking_id, "C00002", True, self.db_path, self.session_id, wrong_customer["data"]["action_id"])
        self.assertEqual(denied["error"], "ownership_verification_failed")


if __name__ == "__main__":
    unittest.main()

