# Streamlit Cloud deployment runbook

This runbook prepares the existing Sahulat project for deployment. It does not apply migrations, reset Supabase, or provision accounts automatically.

## Streamlit Secrets

Add these keys under **App settings → Secrets**. Values below are placeholders.

```toml
LLM_PROVIDER = "groq"
INTENT_PROVIDER = "groq"
CHAT_PROVIDER = "groq"
SPECIALIST_PROVIDER = "groq"
FALLBACK_PROVIDER = ""
GROQ_API_KEY = "<secret>"
GROQ_MODEL = "openai/gpt-oss-20b"
DB_BACKEND = "postgres"
DATABASE_URL = "<tls-postgresql-connection-string>"
SUPABASE_URL = "https://<project>.supabase.co"
SUPABASE_PUBLISHABLE_KEY = "<publishable-key>"
APP_BASE_URL = "https://<app>.streamlit.app"
LLM_TIMEOUT_SECONDS = "25"
LLM_OVERALL_TIMEOUT_SECONDS = "45"
LLM_MAX_RETRIES = "0"
LLM_MAX_TOOL_ROUNDS = "2"
DB_CONNECT_TIMEOUT_SECONDS = "10"
```

Do not add `SUPABASE_SERVICE_ROLE_KEY` to the normal application. Gemini settings can be omitted because fallback is disabled. If Gemini is enabled in a future change, add its key only after an explicit verification and configuration review.

## Supabase URL configuration

In the existing Supabase project, open **Authentication → URL Configuration**:

- Site URL: `https://<app>.streamlit.app`
- Redirect URLs: `https://<app>.streamlit.app` and `http://localhost:8501`
- Add an exact custom HTTPS domain only when it is deployed.

The app uses the existing PKCE callback handler and clears the one-time `code` query parameter after exchange. Keep email verification enabled and retain the two-emails-per-hour limit. Avoid wildcard redirect URLs.

## First admin

Create and verify a normal Auth user, obtain its UUID in trusted operator tooling, then run from a protected shell:

```bash
export SUPABASE_URL="https://<project>.supabase.co"
export SUPABASE_SERVICE_ROLE_KEY="<operator-only-secret>"
python scripts/provision_admin.py --user-id <verified-auth-uuid>
```

The service-role key must never be stored in GitHub, Streamlit Cloud customer secrets, application logs, or the browser.

## Release smoke test

1. Open the app and verify the landing page.
2. Sign in with a verified customer account.
3. Search a provider, inspect availability, and create a confirmed pending booking.
4. Confirm payment remains simulated and ownership-protected.
5. Sign in as an approved admin and verify live dashboard data.
6. Verify admin lifecycle actions create audit rows.
7. Verify a normal customer cannot access admin operations.
8. Review Agent Activity for sanitized output only.
9. Log out and verify protected routes are blocked.

## Rollback

Rollback the application by redeploying the previous approved Git commit in Streamlit Cloud. Do not reset or recreate Supabase. Database restoration or migration rollback requires a separately approved, verified backup procedure.
