# Sahulat AI Concierge — Platform Upgrade Chunk 5

## Status

Authentication migrations `0003_authentication.sql` and `0004_pending_registration.sql` have been applied successfully to Supabase after explicit approval. No authentication accounts were created automatically. A final dry-run confirmed:

- `0001_initial_schema.sql`: already applied
- `0002_security.sql`: already applied
- `0003_authentication.sql`: applied
- `0004_pending_registration.sql`: applied

Existing PostgreSQL records were preserved.

Pre-migration PostgreSQL backup: `.backups/postgres_application_backup_20261209T095104Z.json`.

## Authentication architecture

- Supabase Auth manages email/password credentials, verification, reset emails, sessions, refresh, and logout.
- The Streamlit UI no longer exposes customer-ID-only login.
- Customer profiles are linked by `auth_user_id` UUID after authenticated registration.
- Existing records require a verified Supabase email matching the stored record before linking; a customer ID alone cannot claim an account.
- `app_user_roles` prepares `customer`, `admin`, and `provider` roles. Public registration never accepts a role.
- Admin roles are provisioned only by `scripts/provision_admin.py` from a trusted operator environment using a verified Supabase Auth UUID and service-role credential.
- The complete admin dashboard is intentionally deferred to Chunk 6.

The application uses a privileged PostgreSQL connection, so RLS is not treated as the only authorization boundary. Sensitive tools require the authenticated UUID to match the customer profile before booking, cancellation, payment, history, session, or pending-confirmation operations.

## Migration 0003

The unapplied migration adds:

- `auth_user_id`, `auth_linked_at`, and account status to application customers.
- Optional Auth UUID links for supplied reference customers.
- Auth UUID ownership fields for pending actions and session context/spend.
- `app_user_roles` with constrained `customer`, `admin`, and `provider` values.
- Unique UUID indexes and authentication-related lookup indexes.
- RLS and self-read policies for authenticated profile and role rows.
- No public or authenticated write grants to private application tables.

The five migrated application customers and 1,200 reference customers are not automatically given Auth accounts or passwords. Existing customer linking requires verified ownership evidence.

Migration tracking records now contain 0001, 0002, and 0003 with checksum tracking. Post-migration counts are unchanged from the backup: 1,200 reference customers, 5 application customers, 4 bookings, 0 overrides, 1 payment, 6 pending actions, 10 session-context rows, 1 session-spend row, and 0 roles.

## Configuration

```dotenv
SUPABASE_URL=https://your-project.supabase.co
SUPABASE_PUBLISHABLE_KEY=<publishable-key>
DATABASE_URL=<tls-postgresql-connection-string>
DB_BACKEND=postgres
```

Only the publishable key belongs in the Streamlit application. `SUPABASE_SERVICE_ROLE_KEY` is optional and restricted to trusted admin provisioning; it must not be exposed to customers, committed, or placed in frontend configuration. The existing `.env` was not overwritten.

Supabase Auth settings should enable email/password, require email confirmation, configure the site URL and password-reset redirect URL, and use SMTP appropriate for deployment.

## Admin provisioning

After reviewing and applying migration 0003:

```bash
SUPABASE_SERVICE_ROLE_KEY=<trusted-only-key> \
python scripts/provision_admin.py --user-id <verified-auth-user-uuid>
```

The script does not create a password, accept a public role request, or assign roles from frontend metadata.

## Tests

- Deterministic and mocked authentication/regression suite: 58 tests passed.
- Mocked Auth tests cover configuration validation, signup verification state, login session handling, UUID validation, and token non-disclosure.
- Streamlit tests confirm customer-ID login is absent and authentication configuration failures are customer-facing.
- Isolated PostgreSQL integration suite passed in a temporary schema with synthetic authenticated UUIDs, covering registration/profile linking, booking confirmation, cancellation, payments, duplicate prevention, session isolation, concurrency, and public-record preservation.
- Public Supabase schema was not modified by tests.
- Live Supabase Auth account testing was not executed because no authorized test email/password was configured. No test account was created and email verification was not disabled.
- New-registration intent is now durable in `pending_customer_registrations`, keyed by Auth UUID, without storing passwords. Verified callbacks can provision the profile in a new browser tab/session.
- The isolated integration suite verified durable intent consumption, one profile row, one customer role row, and repeated-registration rejection for the same Auth UUID.
- Actual Streamlit authentication screen inspection passed: sign-in screen rendered with email/password fields, Soft Mint styling, and no customer-ID field.
- Read-only backend checks confirmed unauthenticated booking history and payment access return `authorization_required` and ordinary role count remains zero.

## Limitations and approval boundary

- `supabase` 2.34.1 is installed and importable in the active environment.
- Email verification and password reset require Supabase dashboard settings and a working email provider.
- A live test account is still required to verify email delivery, verification, login, logout, reset, and refresh end-to-end.
- Existing customer linking cannot prove ownership from synthetic CSV data without a verified matching email; unmatched records remain unlinked.
- Full admin dashboard, provider access, and provider booking permissions are deferred.
- Streamlit Cloud has not been redeployed.

The migration was applied with:

```bash
python scripts/apply_supabase_migrations.py --dry-run
python scripts/apply_supabase_migrations.py --apply
```

Before live Auth testing, configure an isolated test account and provide its credentials through temporary environment variables only:

```bash
export SUPABASE_TEST_EMAIL='your-authorized-test-email'
export SUPABASE_TEST_PASSWORD='temporary-test-password'
```

Require email confirmation in Supabase Auth; do not disable it for testing. After the verification email is received, rerun the live Auth test harness or perform the UI test manually, then remove the temporary variables.
