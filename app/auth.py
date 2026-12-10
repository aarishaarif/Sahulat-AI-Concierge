"""Supabase Auth client and non-sensitive authentication configuration."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Any

from app.config import PROJECT_ROOT, configured_value


class AuthConfigurationError(RuntimeError):
    """Raised when the public Supabase Auth configuration is incomplete."""


class AuthError(RuntimeError):
    """Raised for customer-facing authentication failures."""


@dataclass(frozen=True)
class AuthConfig:
    url: str
    publishable_key: str
    service_role_key_present: bool = False


def _load_dotenv() -> None:
    try:
        from dotenv import load_dotenv
        load_dotenv(dotenv_path=PROJECT_ROOT / ".env")
    except ImportError:
        pass


def load_auth_config() -> AuthConfig:
    _load_dotenv()
    url = str(configured_value("SUPABASE_URL", "")).strip()
    key = str(configured_value("SUPABASE_PUBLISHABLE_KEY", "")).strip() or str(configured_value("SUPABASE_ANON_KEY", "")).strip()
    if not url or not key:
        raise AuthConfigurationError("Supabase Auth is not configured. Set SUPABASE_URL and SUPABASE_PUBLISHABLE_KEY.")
    if not url.startswith("https://"):
        raise AuthConfigurationError("SUPABASE_URL must use HTTPS.")
    return AuthConfig(url, key, bool(str(configured_value("SUPABASE_SERVICE_ROLE_KEY", "")).strip()))


def _error_message(exc: BaseException) -> str:
    text = str(exc).lower()
    if "invalid login credentials" in text or "invalid credentials" in text:
        return "The email or password is incorrect."
    if "already registered" in text or "already exists" in text:
        return "An account with this email already exists. Try signing in instead."
    if "email not confirmed" in text:
        return "Please verify your email address before signing in."
    if "password" in text and ("weak" in text or "short" in text):
        return "Choose a stronger password with at least 8 characters."
    return "Authentication could not be completed. Please try again shortly."


class SupabaseAuth:
    """Small wrapper that keeps Supabase Auth calls out of UI code."""

    def __init__(self, config: AuthConfig | None = None, client: Any = None):
        self.config = config or load_auth_config()
        if client is not None:
            self.client = client
            return
        try:
            from supabase import create_client
            self.client = create_client(self.config.url, self.config.publishable_key)
        except ImportError as exc:
            raise AuthConfigurationError("Install the supabase package to enable authentication.") from exc
        except Exception as exc:
            raise AuthError(_error_message(exc)) from exc

    @staticmethod
    def _user_id(result: Any) -> str | None:
        user = getattr(result, "user", None)
        return str(getattr(user, "id", "")) or None

    def sign_up(self, email: str, password: str, metadata: dict[str, Any] | None = None) -> dict[str, Any]:
        try:
            result = self.client.auth.sign_up({
                "email": email.strip().lower(),
                "password": password,
                "options": {"data": metadata or {}},
            })
            user = getattr(result, "user", None)
            identities = getattr(user, "identities", None)
            return {
                "user_id": self._user_id(result),
                "session": getattr(result, "session", None),
                "user": user,
                "email_verification_required": getattr(result, "session", None) is None,
                "is_new_user": bool(identities) if identities is not None else True,
            }
        except Exception as exc:
            raise AuthError(_error_message(exc)) from exc

    def sign_in(self, email: str, password: str) -> dict[str, Any]:
        try:
            result = self.client.auth.sign_in_with_password({"email": email.strip().lower(), "password": password})
            user_id = self._user_id(result)
            if not user_id:
                raise AuthError("Sign-in did not return a valid authenticated user.")
            return {"user_id": user_id, "session": getattr(result, "session", None), "user": getattr(result, "user", None)}
        except AuthError:
            raise
        except Exception as exc:
            raise AuthError(_error_message(exc)) from exc

    def set_session(self, access_token: str, refresh_token: str) -> Any:
        try:
            return self.client.auth.set_session(access_token, refresh_token)
        except Exception as exc:
            raise AuthError(_error_message(exc)) from exc

    def exchange_code_for_session(self, code: str) -> dict[str, Any]:
        try:
            result = self.client.auth.exchange_code_for_session(code)
            user = getattr(result, "user", None)
            session = getattr(result, "session", None)
            user_id = self._user_id(result)
            if not user_id or session is None:
                raise AuthError("The authentication callback did not return a valid session.")
            return {"user_id": user_id, "session": session, "user": user}
        except AuthError:
            raise
        except Exception as exc:
            raise AuthError(_error_message(exc)) from exc

    def refresh_session(self, refresh_token: str) -> Any:
        try:
            return self.client.auth.refresh_session(refresh_token)
        except Exception as exc:
            raise AuthError(_error_message(exc)) from exc

    def reset_password(self, email: str) -> None:
        try:
            self.client.auth.reset_password_for_email(email.strip().lower())
        except Exception as exc:
            raise AuthError(_error_message(exc)) from exc

    def sign_out(self) -> None:
        try:
            self.client.auth.sign_out()
        except Exception as exc:
            raise AuthError(_error_message(exc)) from exc
