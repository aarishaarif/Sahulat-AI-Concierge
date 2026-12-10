import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from app.llm_config import LLMConfig, LLMConfigurationError, load_llm_config
from app.llm_graph import _classify_node
from app.llm_runtime import clear_provider_circuits, mark_provider_failure, provider_order


class ProviderConfigTests(unittest.TestCase):
    def test_groq_only_does_not_require_gemini(self):
        values = {
            "LLM_PROVIDER": "groq", "GROQ_API_KEY": "groq-test",
            "GOOGLE_API_KEY": "", "INTENT_PROVIDER": "groq",
            "CHAT_PROVIDER": "groq", "SPECIALIST_PROVIDER": "groq",
        }
        with patch.dict(os.environ, values, clear=False):
            config = load_llm_config()
        self.assertEqual(config.intent_provider, "groq")
        self.assertEqual(config.groq_api_key, "groq-test")

    def test_gemini_only_does_not_require_groq(self):
        values = {
            "LLM_PROVIDER": "gemini", "GOOGLE_API_KEY": "google-test",
            "GROQ_API_KEY": "", "INTENT_PROVIDER": "gemini",
            "CHAT_PROVIDER": "gemini", "SPECIALIST_PROVIDER": "gemini",
        }
        with patch.dict(os.environ, values, clear=False):
            config = load_llm_config()
        self.assertEqual(config.specialist_provider, "gemini")

    def test_hybrid_requires_only_selected_primary_and_fallback_keys(self):
        values = {
            "LLM_PROVIDER": "hybrid", "GROQ_API_KEY": "groq-test",
            "GOOGLE_API_KEY": "google-test", "INTENT_PROVIDER": "groq",
            "CHAT_PROVIDER": "gemini", "SPECIALIST_PROVIDER": "groq",
            "FALLBACK_PROVIDER": "gemini",
        }
        with patch.dict(os.environ, values, clear=False):
            config = load_llm_config()
        self.assertEqual(config.provider, "hybrid")
        self.assertEqual(config.fallback_provider, "gemini")

    def test_missing_selected_provider_is_explicit(self):
        values = {"LLM_PROVIDER": "groq", "GROQ_API_KEY": "", "GOOGLE_API_KEY": ""}
        with patch.dict(os.environ, values, clear=False):
            with self.assertRaisesRegex(LLMConfigurationError, "GROQ_API_KEY"):
                load_llm_config()

    def test_classification_uses_one_bounded_fallback_provider(self):
        class Model:
            def __init__(self, fails=False):
                self.fails = fails

            def with_structured_output(self, *_args, **_kwargs):
                return self

            def invoke(self, _messages):
                if self.fails:
                    raise TimeoutError("provider timeout")
                return SimpleNamespace(specialist="policy_support")

        config = LLMConfig(
            api_key="groq", model="primary", provider="hybrid",
            intent_provider="groq", chat_provider="groq", specialist_provider="groq",
            fallback_provider="gemini", groq_api_key="groq", gemini_api_key="gemini",
            groq_model="primary", gemini_model="secondary",
        )
        state = {"message": "What is the refund policy?", "session_id": "fallback-test", "conversation_history": [], "metrics": {}}
        clear_provider_circuits()
        with patch("app.llm_graph._make_llm", side_effect=lambda _config, provider: Model(provider == "groq")):
            result = _classify_node(state, config)
        self.assertEqual(result["specialist"], "policy_support")
        self.assertEqual(result["metrics"]["fallback_events"], 1)

    def test_open_primary_circuit_uses_available_fallback(self):
        config = LLMConfig(
            api_key="groq", model="primary", provider="hybrid",
            intent_provider="groq", chat_provider="groq", specialist_provider="groq",
            fallback_provider="gemini", groq_api_key="groq", gemini_api_key="gemini",
            groq_model="primary", gemini_model="secondary",
        )
        clear_provider_circuits()
        mark_provider_failure("groq")
        try:
            self.assertEqual(provider_order(config, "groq"), ["gemini"])
        finally:
            clear_provider_circuits()

    def test_health_parser_failure_uses_bounded_safe_route_recovery(self):
        try:
            from langchain_core.exceptions import OutputParserException
        except ImportError:
            self.skipTest("optional LangChain runtime is not installed")

        class BrokenStructuredModel:
            def with_structured_output(self, *_args, **_kwargs):
                return self

            def invoke(self, _messages):
                raise OutputParserException("malformed structured response")

        config = LLMConfig(
            api_key="groq", model="primary", provider="groq",
            intent_provider="groq", chat_provider="groq", specialist_provider="groq",
            groq_api_key="groq", groq_model="primary",
        )
        state = {"message": "I need a GP appointment in Clifton", "session_id": "health-parser-recovery", "conversation_history": [], "metrics": {}}
        clear_provider_circuits()
        with patch("app.llm_graph._make_llm", return_value=BrokenStructuredModel()):
            result = _classify_node(state, config)
        self.assertEqual(result["specialist"], "health_appointments")
        self.assertEqual(result["metrics"]["structured_recovery_events"], 1)


if __name__ == "__main__":
    unittest.main()
