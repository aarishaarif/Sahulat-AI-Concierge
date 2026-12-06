import tempfile
import unittest
from pathlib import Path

import pandas as pd

from app.config import DATA_DIR
from app.specialist_agents import HealthAppointmentsAgent, HomeServicesAgent, PolicySupportAgent


class SpecialistAgentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.customers = pd.read_csv(DATA_DIR / "customers.csv")
        cls.services = pd.read_csv(DATA_DIR / "services.csv")
        cls.providers = pd.read_csv(DATA_DIR / "providers.csv")
        cls.availability = pd.read_csv(DATA_DIR / "provider_availability.csv")
        cls.customer_id = cls.customers.iloc[0]["customer_id"]

        cls.home_provider = cls.providers[cls.providers["category"] == "Home Services"].iloc[0]
        cls.home_service = cls.services[cls.services["service_id"] == cls.home_provider["service_id"]].iloc[0]
        cls.health_provider = cls.providers[cls.providers["category"] == "Health"].iloc[0]
        cls.health_service = cls.services[cls.services["service_id"] == cls.health_provider["service_id"]].iloc[0]
        cls.home_area = cls.home_provider["areas_served"].split(";")[0]
        cls.health_area = cls.health_provider["areas_served"].split(";")[0]
        home_slot = cls.availability[cls.availability["provider_id"] == cls.home_provider["provider_id"]].iloc[0]
        cls.date, cls.slot = home_slot["date"], home_slot["slot"]

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp_dir.name) / "agents.sqlite3"

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_home_agent_collects_confirmation_and_calls_limited_tools(self):
        agent = HomeServicesAgent()
        missing = agent.handle({"action": "search", "service_name_or_id": self.home_service["service_name"]})
        self.assertEqual(missing["status"], "needs_input")
        found = agent.handle({"action": "search", "service_name_or_id": self.home_service["service_name"], "area": self.home_area})
        self.assertEqual(found["status"], "completed")
        not_confirmed = agent.handle({
            "action": "create_booking", "customer_id": self.customer_id,
            "provider_id": self.home_provider["provider_id"], "service_id": self.home_service["service_id"],
            "date": self.date, "slot": self.slot, "area": self.home_area,
            "quoted_price_pkr": int(self.home_service["min_price_pkr"]), "db_path": self.db_path,
        })
        self.assertEqual(not_confirmed["status"], "confirmation_required")
        self.assertEqual(agent.allowed_tools, frozenset({"search_providers", "check_availability", "create_booking", "cancel_booking"}))

    def test_health_agent_rejects_non_health_and_supports_health_search(self):
        agent = HealthAppointmentsAgent()
        rejected = agent.handle({"action": "search", "service_name_or_id": self.home_service["service_name"], "area": self.home_area})
        self.assertEqual(rejected["error"], "not_health_service")
        found = agent.handle({"action": "search", "service_name_or_id": self.health_service["service_name"], "area": self.health_area})
        self.assertEqual(found["status"], "completed")
        self.assertEqual(found["agent"], "Health Appointments Agent")

    def test_policy_agent_is_faq_grounded_and_escalates_safety(self):
        agent = PolicySupportAgent()
        missing = agent.handle({})
        self.assertEqual(missing["status"], "needs_input")
        response = agent.handle({"query": "urgent safety issue"})
        self.assertEqual(response["status"], "completed")
        self.assertEqual(response["escalation"], "urgent_safety")
        self.assertEqual(response["tool_calls"][0]["tool"], "retrieve_policy")
        unsupported = agent.handle({"query": "drone delivery policy"})
        self.assertEqual(unsupported["escalation"], "support_recommended")
        self.assertIn("support", unsupported["message"].lower())


if __name__ == "__main__":
    unittest.main()

