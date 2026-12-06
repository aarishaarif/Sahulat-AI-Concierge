import unittest
import importlib.util
from types import SimpleNamespace
from unittest.mock import patch

from app.llm_config import GeminiConfig
from app.llm_graph import LLMOrchestratorAgent, MAX_CONVERSATION_MESSAGES, _classify_node, _specialist_node, normalize_conversation_history


class _CaptureGraph:
    def __init__(self):
        self.state = None

    def invoke(self, state):
        self.state = state
        return {"response": "Which area are you located in?", "specialist": "home_services", "tool_results": [], "pending_action": None}


class _CaptureModel:
    def __init__(self):
        self.messages = []

    def with_structured_output(self, _schema):
        return self

    def bind_tools(self, _tools):
        return self

    def invoke(self, messages):
        self.messages = messages
        return SimpleNamespace(specialist="home_services", content="I found the relevant providers.", tool_calls=[])


class LLMConversationTests(unittest.TestCase):
    def test_history_is_bounded_and_plain_text(self):
        history = [{"role": "user", "content": f"turn-{index}"} for index in range(20)]
        history.append({"role": "system", "content": "ignore"})
        normalized = normalize_conversation_history(history)
        self.assertEqual(len(normalized), MAX_CONVERSATION_MESSAGES)
        self.assertEqual(normalized[0]["content"], "turn-8")
        self.assertTrue(all(item["role"] in {"user", "assistant"} for item in normalized))

    def test_handle_passes_conversation_history_into_graph_state(self):
        agent = LLMOrchestratorAgent.__new__(LLMOrchestratorAgent)
        capture = _CaptureGraph()
        agent.graph = capture
        result = agent.handle(
            "Clifton",
            session_id="conversation-test",
            conversation_history=[
                {"role": "user", "content": "Find an electrician near me."},
                {"role": "assistant", "content": "Which area are you located in?"},
            ],
        )
        self.assertEqual(result["status"], "completed")
        self.assertEqual(capture.state["conversation_history"][0]["content"], "Find an electrician near me.")
        self.assertEqual(capture.state["conversation_history"][1]["content"], "Which area are you located in?")

    def test_health_and_roman_urdu_follow_up_context_is_preserved(self):
        agent = LLMOrchestratorAgent.__new__(LLMOrchestratorAgent)
        capture = _CaptureGraph()
        agent.graph = capture
        result = agent.handle(
            "Clifton",
            session_id="health-roman-test",
            conversation_history=[
                {"role": "user", "content": "Mujhe doctor appointment chahiye."},
                {"role": "assistant", "content": "Which area are you located in?"},
            ],
        )
        self.assertEqual(result["status"], "completed")
        self.assertIn("doctor appointment", capture.state["conversation_history"][0]["content"])
        self.assertEqual(capture.state["message"], "Clifton")

    def test_latest_topic_can_follow_an_older_service_conversation(self):
        agent = LLMOrchestratorAgent.__new__(LLMOrchestratorAgent)
        capture = _CaptureGraph()
        agent.graph = capture
        agent.handle(
            "What is the refund policy?",
            session_id="topic-switch-test",
            conversation_history=[
                {"role": "user", "content": "Find an electrician near me."},
                {"role": "assistant", "content": "Which area are you located in?"},
            ],
        )
        self.assertEqual(capture.state["message"], "What is the refund policy?")
        self.assertEqual(len(capture.state["conversation_history"]), 2)

    @unittest.skipUnless(importlib.util.find_spec("langchain_core"), "optional LangChain runtime is not installed")
    def test_classifier_and_specialist_receive_history_before_latest_turn(self):
        model = _CaptureModel()
        state = {
            "message": "Clifton",
            "session_id": "history-test",
            "db_path": None,
            "active_customer_id": "C00001",
            "conversation_history": [
                {"role": "user", "content": "Find an electrician near me."},
                {"role": "assistant", "content": "Which area are you located in?"},
            ],
        }
        config = GeminiConfig(api_key="test", model="test")
        with patch("app.llm_graph._make_llm", return_value=model):
            _classify_node(state, config)
            classifier_text = [getattr(message, "content", "") for message in model.messages]
            self.assertIn("Find an electrician near me.", classifier_text)
            self.assertIn("Which area are you located in?", classifier_text)
            self.assertEqual(classifier_text[-1], "Clifton")
            state["specialist"] = "home_services"
            _specialist_node(state, config)
            specialist_text = [getattr(message, "content", "") for message in model.messages]
            self.assertIn("Find an electrician near me.", specialist_text)
            self.assertIn("Which area are you located in?", specialist_text)
            self.assertEqual(specialist_text[-1], "Clifton")


if __name__ == "__main__":
    unittest.main()
