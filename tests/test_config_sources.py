import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from app.config import configured_value


class ConfigurationSourceTests(unittest.TestCase):
    def test_environment_value_has_priority_including_empty_fallback(self):
        with patch.dict(os.environ, {"FALLBACK_PROVIDER": ""}, clear=False):
            self.assertEqual(configured_value("FALLBACK_PROVIDER", "gemini"), "")

    def test_missing_streamlit_secret_falls_back_to_default(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(configured_value("UNSET_SAHULAT_SETTING", "default"), "default")

    def test_streamlit_secret_is_used_when_environment_is_absent(self):
        fake_streamlit = SimpleNamespace(secrets={"GROQ_MODEL": "secret-model"})
        with patch.dict(os.environ, {}, clear=True), patch.dict(sys.modules, {"streamlit": fake_streamlit}):
            self.assertEqual(configured_value("GROQ_MODEL", "default-model"), "secret-model")


if __name__ == "__main__":
    unittest.main()
