# Sahulat AI Concierge — Chunk 6 completion report

## Architecture

The admin workspace is a separate Streamlit route with a dedicated Admin Login entry point. It reuses Supabase Auth for credentials, then checks the authenticated UUID against `app_user_roles` on the server through `app.admin.require_admin`. Session state and hidden buttons are not authorization controls. Every admin database query repeats the role check.

The dashboard is read-only in this chunk. Booking acceptance/rejection and all other administrative mutations remain out of scope for Chunk 7.

## Implemented

- Live overview KPIs and charts for bookings, statuses, categories, and popular services.
- Booking search, status filtering, pagination, and pending-first ordering.
- Customer listing with application/reference source labels, masked email/phone values, and booking history.
- Provider filtering from the preserved CSV dataset.
- Simulated payment records clearly labelled as simulated.
- Sanitized agent telemetry and administrative access audit events using the existing redacted trace log.
- Settings page with first-admin provisioning instructions.
- Isolated admin sidebar and logout flow; customer navigation is not shown to admins.

## Provision the first administrator

1. Create a normal Supabase Auth user and complete email verification.
2. Obtain that user’s Auth UUID from a trusted Supabase operator environment.
3. Set `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY` only in that trusted environment.
4. Confirm the authentication migration is applied, then run:

```bash
python scripts/provision_admin.py --user-id <VERIFIED_SUPABASE_AUTH_UUID>
```

The script verifies the Auth user exists and inserts only the `admin` role. It never creates a password, accepts public role requests, or hardcodes credentials.

## Database changes

No new production migration was created or applied for Chunk 6. Existing tables provide the live dashboard records, and the existing sanitized JSONL trace provides agent activity and audit events. No production schema command was run.

## Verification

- Targeted regression tests: **24 passed**.
- Full suite via the available `pytest`: **55 passed, 1 skipped, 2 failed**.
- The two failures are pre-existing LLM tests run by `/home/arisha/miniconda3/bin/pytest`; that interpreter cannot import the declared `langchain_core` dependency. The project `.venv` contains `langchain_core`, but does not contain pytest (`python -m pytest` therefore cannot run there).
- `python -m py_compile app/admin.py streamlit_app.py`: passed.
- `git diff --check`: passed.
- No live Supabase integration test was run because no production database operation was authorized.

## Limitations

The dashboard currently has no booking status mutation, provider management, notifications, custom SMTP, Google Sign-In, RAG/Qdrant, or customer UI redesign. Provider availability and verification are displayed from the preserved dataset; future provider management must add its own backend authorization and audited mutations.
