# Sahulat AI Concierge — Platform Upgrade Chunk 3

## Scope and current database

This chunk prepares database backup and PostgreSQL/Supabase migration. No migration was executed, no rows were deleted or rewritten, and no chatbot, provider, LangGraph, guardrail, or frontend behavior was changed.

The application database is:

`/home/arisha/Desktop/sahulat-concierge/.sahulat_tools.sqlite3`

Both `app/tools.py` and `app/guardrails.py` use this path as their default. `streamlit_app.py` passes the same path as `DB_PATH`. The SQLite file was 86,016 bytes at inspection time. It uses the default `delete` journal mode, has SQLite foreign-key enforcement disabled, and returned `ok` from `PRAGMA integrity_check`.

## Backup result

A consistent backup was created with Python's `sqlite3.Connection.backup()` API:

[sahulat_tools_20261208T195534Z.sqlite3](../../.backups/sahulat_tools_20261208T195534Z.sqlite3)

The backup is 86,016 bytes. Both source and backup returned `PRAGMA integrity_check = ok`; the SQLite schema signature matched exactly; and table counts were compared after the backup and matched exactly. The backup directory is excluded from Git through `.gitignore`; no CSV or credential export was created.

| Table | Source rows | Backup rows | Notes |
|---|---:|---:|---|
| `app_bookings` | 3 | 3 | All currently `Pending` |
| `app_customers` | 5 | 5 | All application-registered `CAPP*` customers |
| `booking_status_overrides` | 0 | 0 | Cancellation override table |
| `pending_actions` | 5 | 5 | 1 confirmed, 4 consumed |
| `session_context` | 10 | 10 | Allow-listed area/language context |
| `session_spend` | 1 | 1 | Spending-limit state |
| `simulated_payments` | 1 | 1 | Simulated payment record |

The backup utility is repeatable:

```bash
python scripts/backup_sqlite.py
```

It writes a UTC timestamped file, verifies source and destination integrity, compares every application table count, and only renames the `.partial` file into place after verification succeeds.

## Current schema, constraints, indexes, and relationships

The database has seven application tables. SQLite primary keys and unique constraints create automatic indexes. Explicit indexes are:

- `idx_app_bookings_customer` on `app_bookings(customer_id)`.
- `idx_app_bookings_provider_slot` on `(provider_id, scheduled_date, slot)`.
- `idx_booking_overrides_booking` on `booking_status_overrides(booking_id)`.
- `idx_payments_booking` on `simulated_payments(booking_id)`.

Declared SQLite foreign keys: none. The application nevertheless has logical relationships:

- `app_bookings.customer_id` refers to either an application customer or a supplied CSV customer; the inspected app rows currently refer to registered application customers.
- `app_bookings.provider_id` and `service_id` refer to the read-only provider/service CSV catalogue.
- `booking_status_overrides.booking_id` refers to an application booking.
- `simulated_payments.booking_id` and `customer_id` refer to an application booking and customer.
- `pending_actions.session_id` is tied to the customer session and its exact serialized action payload; it is the confirmation guardrail boundary.
- `session_context`, `session_spend`, and `pending_actions` are keyed by session identifiers and are not customer-directory tables.

The proposed PostgreSQL DDL is in [docs/database/postgresql_schema.sql](../database/postgresql_schema.sql). It is not run against Supabase.

## SQLite-specific migration findings

The following code will require a PostgreSQL repository/adapter or query changes:

1. `sqlite3.connect`, `sqlite3.Row`, connection-per-operation handling, and `PRAGMA` calls must be replaced with a PostgreSQL connection pool or Supabase/PostgREST access layer.
2. `?` parameter placeholders must become the selected PostgreSQL client style, normally `%s` for psycopg or bound parameters through SQLAlchemy.
3. `INSERT OR REPLACE INTO booking_status_overrides` must become `INSERT ... ON CONFLICT (booking_id) DO UPDATE`; PostgreSQL has no SQLite `OR REPLACE` behavior.
4. Existing `ON CONFLICT ... DO UPDATE` statements are conceptually portable, but their placeholders and transaction handling still need adaptation.
5. SQLite's dynamic typing should become explicit PostgreSQL types: `date`, `time`, `timestamptz`, `integer`, `varchar`, and `jsonb`. `payload_json` is a good `jsonb` candidate.
6. `datetime.now().isoformat(timespec="seconds")` should become timezone-aware UTC timestamps. PostgreSQL `timestamptz` should be used consistently.
7. `_next_id()` uses a text-prefix scan and descending sort. It is not concurrency-safe. Migration should retain existing IDs but use a PostgreSQL sequence, UUID allocation, or an atomic counter for future IDs.
8. SQLite currently has foreign-key enforcement disabled. PostgreSQL should enforce the relationships after an orphan audit and after deciding how supplied CSV customers are represented.
9. `CREATE TABLE IF NOT EXISTS` and `CREATE INDEX IF NOT EXISTS` are startup-time schema creation. Supabase should use versioned migrations rather than application startup DDL.
10. SQLite `:memory:` test databases and direct file paths need a PostgreSQL test fixture or a repository abstraction; the business tests should remain runnable against a disposable PostgreSQL schema.

## CSV and customer-record strategy

The clean CSV pack remains read-only catalogue/source data. Current row counts are 1,200 supplied customers, 8,073 supplied bookings, and 5,088 supplied payments, in addition to provider, service, availability, and review data. The application SQLite database contains five newly registered customers and three app-created bookings; the five registered customer IDs do not overlap the supplied customer IDs.

Recommended migration model:

- Import the clean CSV files into versioned `source_*` or catalogue tables with an `origin = 'supplied_csv'` marker and an import batch ID.
- Preserve the five `CAPP*` records as application-owned customer rows with `origin = 'app_registered'`.
- Keep supplied historical bookings/payments distinguishable from app-created bookings/payments. Do not merge them by ID unless collisions and semantics are explicitly audited.
- Either expose a compatibility view that unions supplied and app-created records, or update the repository layer so the current `retrieve_*` behavior remains unchanged.
- Import current SQLite app tables only after the backup is verified. Preserve IDs, timestamps, statuses, serialized pending-action payloads, session spend, and session context.
- Before enabling foreign keys, verify every app booking/payment/override relationship and resolve any missing source references.

## Proposed migration strategy

1. Freeze application writes during the migration window and create a fresh SQLite backup with `scripts/backup_sqlite.py`.
2. Verify source integrity, backup integrity, table counts, schema version, and a SHA-256 digest. Store the digest beside the backup in a protected recovery record; do not commit it with sensitive data.
3. Create a separate Supabase project or staging schema using the proposed versioned DDL. Enable Row Level Security only after service-role migration access is configured and tested.
4. Load source CSV data into staging `source_*` tables with batch metadata. Validate row counts and key uniqueness.
5. Load SQLite application tables into the corresponding application tables while preserving IDs. Run orphan, duplicate, nullability, status, amount, and timestamp checks.
6. Compare counts and business aggregates between SQLite and staging. Test customer lookup, booking history, availability lookup, pending confirmation validation, cancellation, and simulated payment behavior against staging.
7. Update the repository adapter behind a feature flag. Keep SQLite read-only fallback available until the staging and production reads match.
8. Enable writes only after a controlled cutover. Take another SQLite backup immediately before cutover and retain it as the rollback source.
9. Monitor errors and transaction outcomes. Roll back the application connection target—not by deleting migrated rows—if validation fails.

No production migration should be attempted from the Streamlit process itself.

## Streamlit Cloud recovery plan

The current database is a local file path and is not a durable database service. Before redeploying or changing the app:

1. Stop writes or place the app in maintenance mode.
2. Run the backup utility in the environment containing the live file, not from a fresh checkout.
3. Download the timestamped SQLite file through a private, access-controlled channel; never expose it through a public Streamlit route or Git.
4. Verify `integrity_check`, table counts, schema, and SHA-256 outside the deployment environment.
5. Encrypt the backup at rest and restrict access to the migration operator/service account.
6. Retain the original file and a read-only recovery copy until the new database passes application-level validation.
7. Restore only into a private persistent volume or staging database. Streamlit Cloud filesystem persistence should not be assumed across redeploys or instance replacement.

This repository cannot inspect or retrieve a remote Streamlit Cloud filesystem, so remote backup availability and deployment retention remain operational limitations requiring the deployment owner.

## Limitations and approval boundary

The backup created in this chunk is verified and local. Supabase credentials, project connection details, RLS policies, a production migration window, and a durable remote backup location were not supplied and were not inferred. No PostgreSQL connection was opened and no migration was executed. Chunk 4 should begin only after approval of this schema, source-data strategy, and recovery plan.
