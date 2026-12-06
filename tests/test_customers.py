import tempfile
import unittest
from pathlib import Path

import pandas as pd

from app.config import DATA_DIR
from app.guardrails import confirm_pending_action, prepare_booking_action
from app.tools import (
    create_booking,
    register_customer,
    retrieve_booking_history,
    validate_customer_id,
)


class CustomerRegistryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.customers = pd.read_csv(DATA_DIR / "customers.csv")
        cls.providers = pd.read_csv(DATA_DIR / "providers.csv")
        cls.services = pd.read_csv(DATA_DIR / "services.csv")
        cls.availability = pd.read_csv(DATA_DIR / "provider_availability.csv")
        cls.existing_id = cls.customers.iloc[0]["customer_id"]
        cls.provider = cls.providers.iloc[0]
        cls.service = cls.services[cls.services["service_id"] == cls.provider["service_id"]].iloc[0]
        cls.area = cls.provider["areas_served"].split(";")[0]
        slot = cls.availability[cls.availability["provider_id"] == cls.provider["provider_id"]].iloc[0]
        cls.date, cls.slot = slot["date"], slot["slot"]

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "customers.sqlite3"

    def tearDown(self):
        self.temp_dir.cleanup()

    def _create_booking(self, customer_id, session_id):
        prepared = prepare_booking_action(
            session_id, customer_id, self.provider["provider_id"], self.service["service_id"],
            self.date, self.slot, self.area, int(self.service["min_price_pkr"]), self.db_path,
        )
        self.assertTrue(prepared["success"])
        self.assertTrue(confirm_pending_action(session_id, prepared["data"]["action_id"], "yes", self.db_path)["success"])
        return create_booking(
            customer_id, self.provider["provider_id"], self.service["service_id"],
            self.date, self.slot, self.area, int(self.service["min_price_pkr"]), True,
            self.db_path, session_id=session_id, confirmation_id=prepared["data"]["action_id"],
        )

    def test_existing_csv_customer_is_available_and_can_book(self):
        validated = validate_customer_id(self.existing_id, self.db_path)
        self.assertTrue(validated["success"])
        self.assertEqual(validated["data"]["origin"], "supplied")
        booking = self._create_booking(self.existing_id, "existing-customer-test")
        self.assertTrue(booking["success"])

    def test_new_customer_is_persisted_and_can_book(self):
        registered = register_customer(
            "Demo Customer",
            self.area,
            email="demo.customer.unique@example.pk",
            phone="03001234567",
            db_path=self.db_path,
        )
        self.assertTrue(registered["success"])
        customer_id = registered["data"]["customer_id"]
        self.assertTrue(customer_id.startswith("CAPP"))
        validated = validate_customer_id(customer_id, self.db_path)
        self.assertTrue(validated["success"])
        self.assertEqual(validated["data"]["origin"], "app_registered")
        booking = self._create_booking(customer_id, "new-customer-test")
        self.assertTrue(booking["success"])
        history = retrieve_booking_history(customer_id, self.db_path)
        self.assertEqual(history["data"]["app_bookings"][0]["origin"], "app_created")

    def test_duplicate_registration_is_rejected(self):
        first = register_customer("Duplicate Test", self.area, email="duplicate@example.pk", db_path=self.db_path)
        self.assertTrue(first["success"])
        duplicate_new = register_customer("Duplicate Test 2", self.area, email="DUPLICATE@example.pk", db_path=self.db_path)
        self.assertFalse(duplicate_new["success"])
        self.assertEqual(duplicate_new["error"], "duplicate_customer")
        duplicate_existing = register_customer("Existing Duplicate", self.area, email=self.customers.iloc[0]["email"], db_path=self.db_path)
        self.assertFalse(duplicate_existing["success"])
        self.assertEqual(duplicate_existing["error"], "duplicate_customer")

    def test_phone_formats_are_canonicalized_without_false_duplicates(self):
        first = register_customer("Phone Format One", self.area, phone="+923001234567", db_path=self.db_path)
        self.assertTrue(first["success"])
        duplicate = register_customer("Phone Format Duplicate", self.area, phone="03001234567", db_path=self.db_path)
        self.assertFalse(duplicate["success"])
        self.assertEqual(duplicate["error"], "duplicate_customer")
        different = register_customer("Phone Format Two", self.area, phone="03011234567", db_path=self.db_path)
        self.assertTrue(different["success"])

    def test_optional_contact_fields_require_one_valid_method(self):
        no_contact = register_customer("No Contact", self.area, db_path=self.db_path)
        self.assertEqual(no_contact["error"], "contact_required")
        invalid_phone = register_customer("Bad Phone", self.area, phone="12345", db_path=self.db_path)
        self.assertEqual(invalid_phone["error"], "invalid_phone")
        invalid_email = register_customer("Bad Email", self.area, email="not-an-email", db_path=self.db_path)
        self.assertEqual(invalid_email["error"], "invalid_email")
        phone_only = register_customer("Phone Only", self.area, phone="03021234567", db_path=self.db_path)
        self.assertTrue(phone_only["success"])
        email_only = register_customer("Email Only", self.area, email="email.only@example.pk", db_path=self.db_path)
        self.assertTrue(email_only["success"])

    def test_unknown_customer_remains_rejected(self):
        result = validate_customer_id("CAPP999999", self.db_path)
        self.assertFalse(result["success"])
        self.assertEqual(result["error"], "unknown_customer")

    def test_invalid_customer_id_format_is_rejected(self):
        result = validate_customer_id("not-a-customer-id", self.db_path)
        self.assertFalse(result["success"])
        self.assertEqual(result["error"], "invalid_customer_id")


if __name__ == "__main__":
    unittest.main()

