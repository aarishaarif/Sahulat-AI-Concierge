import time
import unittest
from unittest.mock import patch

from app.data_loader import load_clean_datasets
from app.llm_config import GeminiConfig
from app.llm_graph import LLMOrchestratorAgent, LLMRuntimeError, _classify_node


class _Graph:
    def invoke(self, state):
        raise LLMRuntimeError("Sahulat could not complete this request within the response deadline. Please try again.")


class LLMReliabilityTests(unittest.TestCase):
    def test_read_only_dataset_is_loaded_once_per_path(self):
        load_clean_datasets.cache_clear()
        first = load_clean_datasets()
        second = load_clean_datasets()
        self.assertIs(first, second)

    def test_follow_up_reuses_previous_specialist_without_classifier_call(self):
        state = {
            "message": "Clifton", "session_id": "follow-up", "previous_specialist": "home_services",
            "conversation_history": [], "metrics": {},
        }
        with patch("app.llm_graph._make_llm") as make_llm:
            result = _classify_node(state, GeminiConfig(api_key="test", model="test"))
        make_llm.assert_not_called()
        self.assertEqual(result["specialist"], "home_services")

    def test_graph_failure_returns_instead_of_leaving_request_pending(self):
        agent = LLMOrchestratorAgent.__new__(LLMOrchestratorAgent)
        agent.graph = _Graph()
        started = time.perf_counter()
        result = agent.handle("Find a plumber", session_id="deadline-test")
        self.assertEqual(result["status"], "llm_error")
        self.assertLess(time.perf_counter() - started, 1)
        self.assertIn("deadline", result["message"])


if __name__ == "__main__":
    unittest.main()
