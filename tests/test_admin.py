import unittest

from app.admin import (
    STATUS_CANCELLED,
    STATUS_COMPLETED,
    STATUS_CONFIRMED,
    STATUS_PENDING,
    STATUS_REJECTED,
    mutate_booking_status,
    valid_status_transition,
)
from app.database import open_database


class AdminBookingLifecycleTests(unittest.TestCase):
    def test_allowed_and_terminal_transitions(self):
        self.assertTrue(valid_status_transition(STATUS_PENDING, STATUS_CONFIRMED))
        self.assertTrue(valid_status_transition(STATUS_PENDING, STATUS_REJECTED))
        self.assertTrue(valid_status_transition(STATUS_PENDING, STATUS_CANCELLED))
        self.assertTrue(valid_status_transition(STATUS_CONFIRMED, STATUS_COMPLETED))
        self.assertTrue(valid_status_transition(STATUS_CONFIRMED, STATUS_CANCELLED))
        self.assertFalse(valid_status_transition(STATUS_COMPLETED, STATUS_CONFIRMED))
        self.assertFalse(valid_status_transition(STATUS_REJECTED, STATUS_CONFIRMED))
        self.assertFalse(valid_status_transition(STATUS_CANCELLED, STATUS_PENDING))

    def test_sqlite_or_unauthenticated_admin_mutation_is_rejected(self):
        connection = open_database(":memory:")
        try:
            result = mutate_booking_status(
                connection,
                None,
                "BAPP000001",
                STATUS_CONFIRMED,
                confirmed=True,
            )
        finally:
            connection.close()
        self.assertFalse(result["success"])
        self.assertEqual(result["error"], "authorization_required")

    def test_rejection_requires_reason_and_confirmation(self):
        connection = open_database(":memory:")
        try:
            missing_confirmation = mutate_booking_status(connection, "not-a-uuid", "BAPP000001", STATUS_REJECTED, confirmed=False)
            missing_reason = mutate_booking_status(connection, "not-a-uuid", "BAPP000001", STATUS_REJECTED, confirmed=True)
        finally:
            connection.close()
        self.assertEqual(missing_confirmation["error"], "authorization_required")
        self.assertEqual(missing_reason["error"], "authorization_required")


if __name__ == "__main__":
    unittest.main()
