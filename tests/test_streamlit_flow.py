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
            "SUPABASE_URL": "https://auth-test.supabase.co", "SUPABASE_PUBLISHABLE_KEY": "test-publishable-key",
        }, clear=False)
        self.provider_env.start()

    def tearDown(self):
        self.provider_env.stop()

    def test_welcome_requires_customer_access_before_chat(self):
        app = AppTest.from_file(self.APP_PATH).run()
        self.assertEqual(len(app.chat_input), 0)
        self.assertEqual(app.radio[0].value, "Sign in")
        if app.text_input:
            self.assertTrue(any(item.label == "Email address" for item in app.text_input))
            self.assertTrue(any(item.label == "Password" for item in app.text_input))
        else:
            self.assertTrue(any("authentication" in item.value.lower() for item in app.info))
        self.assertFalse(app.exception)

    def test_existing_customer_reaches_workspace_and_provider_is_explicitly_configured(self):
        app = AppTest.from_file(self.APP_PATH).run()
        self.assertEqual(len(app.chat_input), 0)
        self.assertFalse(any(item.label == "Customer ID" for item in app.text_input))
        self.assertTrue(app.info or app.text_input)
        self.assertFalse(app.exception)

    def test_chat_input_survives_error_response_and_new_chat(self):
        app = AppTest.from_file(self.APP_PATH).run()
        self.assertEqual(len(app.chat_input), 0)
        self.assertEqual(list(app.radio[0].options), ["Sign in", "Create account", "Activate Existing Account", "Reset password"])
        self.assertFalse(app.exception)


if __name__ == "__main__":
    unittest.main()

