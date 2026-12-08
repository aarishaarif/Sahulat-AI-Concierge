import unittest
import os
from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest


class StreamlitFlowTests(unittest.TestCase):
    APP_PATH = str(Path(__file__).resolve().parents[1] / "streamlit_app.py")

    def setUp(self):
        # Streamlit UI tests must not make live provider calls, even when a
        # developer's local .env contains credentials.
        self.provider_env = patch.dict(os.environ, {
            "GROQ_API_KEY": "", "GOOGLE_API_KEY": "", "LLM_PROVIDER": "groq",
        }, clear=False)
        self.provider_env.start()

    def tearDown(self):
        self.provider_env.stop()

    def test_welcome_requires_customer_access_before_chat(self):
        app = AppTest.from_file(self.APP_PATH).run()
        self.assertEqual(len(app.chat_input), 0)
        self.assertEqual(app.radio[0].value, "Existing customer")
        self.assertEqual(app.text_input[0].label, "Customer ID")
        self.assertFalse(any(item.label == "Customer ID" for item in app.selectbox))
        self.assertFalse(app.exception)

    def test_existing_customer_reaches_workspace_and_provider_is_explicitly_configured(self):
        app = AppTest.from_file(self.APP_PATH).run()
        app.text_input[0].set_value("C00001")
        app.button[0].click().run()
        self.assertTrue(any(item.label == "AI Concierge" for item in app.button))
        next(item for item in app.button if item.label == "AI Concierge").click().run()
        self.assertTrue(any("AI service is not configured" in item.value for item in app.error))
        self.assertEqual(len(app.chat_input), 1)
        self.assertEqual(app.chat_input[0].proto.placeholder, "Ask Sahulat anything...")
        self.assertTrue(any(item.label == "New Chat" for item in app.button))
        self.assertFalse(app.exception)

    def test_chat_input_survives_error_response_and_new_chat(self):
        app = AppTest.from_file(self.APP_PATH).run()
        app.text_input[0].set_value("C00001")
        app.button[0].click().run()
        next(item for item in app.button if item.label == "AI Concierge").click().run()
        app.chat_input[0].set_value("Find an electrician near me").run()
        self.assertFalse(app.exception)
        self.assertEqual(len(app.chat_input), 1)
        next(item for item in app.button if item.label == "New Chat").click().run()
        self.assertFalse(app.exception)
        self.assertEqual(len(app.chat_input), 1)


if __name__ == "__main__":
    unittest.main()

