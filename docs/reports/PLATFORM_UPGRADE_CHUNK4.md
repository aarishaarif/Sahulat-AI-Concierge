# Sahulat AI Concierge — Platform Upgrade Chunk 4

## Scope and migration status

This chunk migrated the approved local SQLite application records to Supabase PostgreSQL while preserving SQLite compatibility. The existing SQLite database was not overwritten.

The application now has a centralized adapter in `app/database.py`. The local application is configured with `DB_BACKEND=postgres`; SQLite remains available as the rollback backend.

## Final database architecture

```text
Application tools and guardrails
              |
       app.database.py
        /            \
   SQLite file     TLS PostgreSQL
   local/tests     Supabase runtime
              |
       same business rules,
       confirmation checks,
       ownership checks,
       spending limits
```

- SQLite uses the existing `.sahulat_tools.sqlite3` path and remains compatible with all current tests.
- PostgreSQL uses psycopg 3 with TLS required unless a stronger `sslmode` is already supplied.
- `psycopg_pool` is used when installed, with a bounded pool of 1–5 connections; the adapter falls back to a direct psycopg connection if the optional pool package is unavailable.
- PostgreSQL schema creation is never performed during application startup.
- `streamlit_app.py` resolves the configured backend once and passes the same database reference to manual and AI-assisted operations.

## Configuration

```dotenv
DB_BACKEND=postgres
DATABASE_URL=
DB_CONNECT_TIMEOUT_SECONDS=10
SQLITE_DB_PATH=
```

For the migrated local application:

```dotenv
DB_BACKEND=postgres
DATABASE_URL=<tls-postgresql-connection-string>
DB_CONNECT_TIMEOUT_SECONDS=10
```

The same variables can be configured as Streamlit Cloud Secrets. Connection strings and credentials are not logged or included in reports. `.env` remains ignored.

## Versioned schema changes

Created:

- `supabase/migrations/0001_initial_schema.sql`
- `supabase/migrations/0002_security.sql`

Both migrations were applied successfully and recorded in `sahulat_schema_migrations` with checksum tracking. The local application now uses `DB_BACKEND=postgres`.

The schema includes:

- Seven application tables plus `reference_customers` for the supplied customer catalogue.
- Text identifiers preserved for `CAPP*`, `BAPP*`, `TAPP*`, and `ACT-*` values.
- PostgreSQL sequences for new application customer, booking, and simulated-payment IDs.
- `timestamptz`, `date`, `time`, integer checks, unique email/phone values, and `jsonb` pending-action payloads.
- Foreign keys where the relationship is valid inside application-owned data: booking overrides and simulated payments reference application bookings.
- A partial unique index preventing concurrent active bookings for the same provider/date/slot.
- Row-level security enabled on private tables and direct grants restricted to `service_role`; `anon` and `authenticated` receive no direct table privileges.

The dual customer source is intentional. Supplied CSV customers are imported into `reference_customers`; newly registered customers remain in `app_customers`. `app_bookings.customer_id` is not incorrectly constrained only to `app_customers`, because valid supplied-customer IDs are also part of the application’s supported customer domain.

## Backup and dry-run result

A fresh backup was created before the migration planning run with SQLite’s backup API:

[sahulat_tools_20261208T205450Z.sqlite3](../../.backups/sahulat_tools_20261208T205450Z.sqlite3)

- Source integrity: `ok`
- Backup integrity: `ok`
- Schema signature: matched
- SHA-256: `e2e9d837f74e23e997a59dc1c9c72597383e14c7ce34cd7f037c67d9bf0ee6e0`
- Table counts: matched the verified Chunk 3 backup

The reusable migration command is:

```bash
python scripts/migrate_sqlite_to_postgres.py --dry-run
```

The script creates a fresh backup, reads source counts and pending-action statuses, validates a destination if configured, and writes a sanitized report under `.backups/`. It requires `--apply` before any destination writes and uses a single transaction. Repeated application uses `ON CONFLICT DO NOTHING` and does not overwrite unrelated destination rows.

The Supabase destination is now reachable and the schema-only migrations are applied. The final read-only data dry-run completed against that schema:

- Mode: `dry_run`
- Destination configured: `true`
- Destination schema ready: `true`
- Source application counts: 5 customers, 3 bookings, 0 overrides, 1 payment, 5 pending actions, 10 session-context rows, 1 session-spend row
- Destination counts before apply: 0 for every application table
- Reference customer rows requested: 1,200
- Actual application-record migration: completed transactionally after approval

The final dry-run report is `.backups/migration_report_20261208T205643Z.json`. The successful apply report is `.backups/migration_report_20261208T205719Z.json` with `verified=true`.

Post-migration counts are: 1,200 reference customers, 5 application customers, 3 bookings, 0 booking overrides, 1 simulated payment, 5 pending actions, 10 session-context rows, and 1 session-spend row. All migrated identifiers were found, and booking/payment/override orphan checks returned zero.

## Migration behavior and safety

Migration order is:

1. `reference_customers` from the unchanged clean CSV.
2. `app_customers`.
3. `app_bookings`.
4. Booking status overrides.
5. Simulated payments.
6. Pending actions.
7. Session context and session spend.

Pending and confirmed actions are preserved for audit, but their destination `status` becomes `expired`; `original_status` retains the source status. This prevents a pre-migration confirmation from authorizing a post-migration transaction.

The PostgreSQL runtime adds these safeguards:

- Sequence-backed application IDs.
- Database uniqueness for normalized customer email/phone.
- Database uniqueness for active provider slots.
- Row locking for PostgreSQL session-spend updates.
- Unique booking payment constraint.
- Single-use confirmation update guarded by the pending status in the `WHERE` clause.
- Transaction rollback on integrity or connection errors.

## Rollback procedure

For local rollback:

1. Stop application writes.
2. Set `DB_BACKEND=sqlite` locally.
3. Keep the original SQLite file and verified backups immutable.
4. Do not delete PostgreSQL rows as a rollback mechanism; use a verified PostgreSQL backup/export for any database rollback.

## Cloud recovery risk

The local backup cannot prove that a separate Streamlit Cloud filesystem contains no additional records. The deployed file must be exported from the live environment before redeployment if it exists. Streamlit Cloud filesystem persistence across redeploys or instance replacement must not be assumed. No cloud filesystem or Supabase project was accessible in this run, so unrecovered remote records remain an operational limitation.

## Tests

- Database preparation, backup, migration planning, tool, guardrail, customer, and Streamlit tests passed locally.
- The full existing suite plus new database tests passed: 54 tests.
- Existing submission evaluation remained 10/10.
- Actual isolated Supabase PostgreSQL integration suite passed. It used a temporary schema and verified registration, lookup, booking confirmation, duplicate booking prevention, simulated payments, duplicate payment prevention, session context, concurrent registration, single-use confirmation, and concurrent provider-slot protection.
- The isolated PostgreSQL integration suite passed in a temporary schema while preserving all migrated public counts; no temporary test schema remained.
- A live Groq LangGraph greeting completed with `openai/gpt-oss-20b`, one LLM invocation, no retry/fallback/timeout, and a measured response of approximately 726 ms inside the orchestrator.
- Streamlit started with PostgreSQL configuration and `/_stcore/health` returned `ok`.
- The first integration attempt exposed a pool search-path issue and was cleaned up; the adapter now applies the configured test search path on every acquired connection.

## Migration commands and status

```bash
python scripts/migrate_sqlite_to_postgres.py --dry-run
python scripts/migrate_sqlite_to_postgres.py --apply
```

These commands were executed successfully. The migration preserves IDs, expires pending/confirmed confirmations while retaining `original_status`, uses conflict-safe inserts, synchronizes sequences, and verifies destination IDs/counts.

Streamlit Cloud records were not recovered or redeployed; this migration covers only the approved local SQLite records.
