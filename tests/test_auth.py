import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from app.auth import AuthConfig, AuthConfigurationError, SupabaseAuth, load_auth_config
from app.authz import valid_user_id


class FakeAuthClient:
    def __init__(self):
        self.auth = self

    def sign_up(self, payload):
        return SimpleNamespace(user=SimpleNamespace(id="11111111-1111-1111-1111-111111111111"), session=None)

    def sign_in_with_password(self, payload):
        return SimpleNamespace(
            user=SimpleNamespace(id="11111111-1111-1111-1111-111111111111", email_confirmed_at="now"),
            session=SimpleNamespace(access_token="access-token", refresh_token="refresh-token"),
        )

    def reset_password_for_email(self, email):
        return None

    def sign_out(self):
        return None


class AuthTests(unittest.TestCase):
    def test_auth_configuration_requires_https_and_public_key(self):
        with patch.dict(os.environ, {"SUPABASE_URL": "", "SUPABASE_PUBLISHABLE_KEY": ""}, clear=False):
            with self.assertRaises(AuthConfigurationError):
                load_auth_config()
        with patch.dict(os.environ, {"SUPABASE_URL": "http://example.test", "SUPABASE_PUBLISHABLE_KEY": "key"}, clear=False):
            with self.assertRaises(AuthConfigurationError):
                load_auth_config()

    def test_mocked_signup_requires_verification_before_profile_link(self):
        service = SupabaseAuth(AuthConfig("https://example.supabase.co", "publishable"), client=FakeAuthClient())
        result = service.sign_up("User@example.com", "strong-password")
        self.assertTrue(result["email_verification_required"])
        self.assertEqual(result["user_id"], "11111111-1111-1111-1111-111111111111")

    def test_mocked_login_returns_session_without_logging_tokens(self):
        service = SupabaseAuth(AuthConfig("https://example.supabase.co", "publishable"), client=FakeAuthClient())
        result = service.sign_in("User@example.com", "strong-password")
        self.assertEqual(result["user_id"], "11111111-1111-1111-1111-111111111111")
        self.assertNotIn("access-token", str(result["user"]))

    def test_invalid_auth_uuid_rejected(self):
        self.assertFalse(valid_user_id("CAPP000001"))
        self.assertTrue(valid_user_id("11111111-1111-1111-1111-111111111111"))


if __name__ == "__main__":
    unittest.main()
