# Platform Upgrade — Chunk 9

## Executive summary

The repository received a final security, reliability, database, AI-runtime, and regression audit. Genuine defects were fixed without adding features, changing the database schema, deleting records, applying a new migration, committing, pushing, or redeploying.

The application is **Ready with limitations**, not unconditionally ready for deployment. The main release conditions are review of a pre-fix integration-run data delta, correction and re-verification of the configured Gemini credential if Gemini is required, and a repeat of the live Groq workflow smoke during a rate-limit-safe window.

## Scope and changes

Audit changes made in this chunk:

- `app/llm_runtime.py`: provider ordering now excludes open circuits and selects an available configured fallback.
- `app/llm_graph.py`: no-provider situations fail with a bounded user-facing runtime error; fallback classification is preserved after a primary failure.
- `app/database.py`: PostgreSQL URL `search_path` is fail-closed by verifying the active schema after connection setup.
- `scripts/run_postgres_integration.py`: isolated integration connections now assert their active schema before any write.
- `scripts/verify_postgres_lifecycle.py`: verification supports both pre- and post-lifecycle backups without double-counting migration 0005.
- `app/admin.py` and `streamlit_app.py`: persisted booking audit rows are displayed only through an independently authorized admin path.
- `streamlit_app.py`: account recovery defaults to the existing-record activation flow when that recovery intent is present.
- `tests/test_provider_config.py`: regression coverage for open-circuit fallback selection.
- Minor stale persistence/lifecycle wording was corrected in `README.md`, `app/tools.py`, and `app/llm_graph.py`.

No new production migration was applied during Chunk 9. Migration 0005 was already approved and applied in the preceding chunk. No records were intentionally deleted or modified by this audit.

## Automated test results

Executed with the project virtual environment (`.venv`):

| Verification | Result |
|---|---|
| Complete unittest regression suite | **65 passed** |
| Python compilation (`app`, `scripts`, `tests`, `streamlit_app.py`) | **Passed** |
| `git diff --check` | **Passed** |
| Deterministic submission evaluation | **10/10, 1.0** |
| Historical hackathon evaluation | Kept separate; not an LLM accuracy metric |

The 10/10 deterministic result validates deterministic scenarios and must not be interpreted as live model quality or LLM accuracy.

## AI and chatbot verification

Groq was verified as the configured primary provider:

- Live basic request: **passed**, approximately 1.3 seconds.
- Live structured request: **passed**.
- Live tool-call request: **passed**.
- Model reported by the runtime: `openai/gpt-oss-20b`.

A live LangGraph smoke used temporary SQLite state and a temporary trace file. In that run, policy, home-services, and Roman Urdu scenarios completed with actual tool selections. Health failed on an output-parser/provider response error; a follow-up and topic-switch attempt hit provider rate limiting. The trace recorded the failures and did not show an unauthorized transaction. This is a partial live smoke result, not a claim that all live conversations are reliable.

Gemini live verification **failed** because the configured Gemini API key was rejected as invalid. Gemini connectivity and fallback are therefore not claimed as working. The bounded fallback/circuit logic was covered by local regression tests, but a live Gemini fallback test requires a valid credential and should be run without exposing it.

The local suite covers routing, specialist agents, tool boundaries, memory/isolation behavior, confirmation guardrails, and provider configuration. Live validation of every English/Roman Urdu, multi-turn, topic-switch, and timeout scenario remains subject to provider availability and rate limits.

## Authentication and authorization

Verified by code inspection, local tests, and PostgreSQL integration coverage:

- Customer and admin operations use authenticated identity and server-side role checks.
- Admin booking operations do not trust frontend session flags alone.
- Customer ownership checks remain enforced.
- Direct navigation and unauthorized customer admin actions are rejected.
- Administrative audit reads and booking mutations are protected independently.
- Existing email-verification and role-based access safeguards were preserved.
- The normal application configuration uses the Supabase publishable key; no service-role key was found in the inspected `.env` variable names.

Password reset, email delivery, session expiry, and real Auth-provider account activation require an authorized live test account and were not repeatedly exercised to avoid consuming the two-emails-per-hour limit.

## Booking lifecycle and payment verification

The live isolated PostgreSQL suite passed checks for:

- registration and lookup;
- booking creation and explicit confirmation;
- conflict detection and concurrent slot protection;
- admin accept, reject-with-reason, and complete lifecycle operations;
- customer status refresh and ownership validation;
- cancellation and rejected-slot release;
- duplicate-payment prevention and spending limits;
- single-use and stale confirmation behavior;
- unauthorized administrative mutation rejection;
- persisted administrative audit events;
- public-data isolation.

Booking and payment statuses remain separate. No real payment gateway or automatic charge was introduced.

## PostgreSQL, backup, and migration verification

The permanent post-migration backup was verified twice:

`.backups/postgres_application_backup_20261210T160817Z.json`

Reported `verified: true`, with no backup errors. It includes all current application tables, including authentication-related application tables and administrative audit records:

| Table | Rows |
|---|---:|
| `sahulat_schema_migrations` | 5 |
| `reference_customers` | 1,200 |
| `app_customers` | 2 |
| `app_bookings` | 5 |
| `booking_status_overrides` | 3 |
| `simulated_payments` | 2 |
| `pending_actions` | 10 |
| `session_context` | 10 |
| `session_spend` | 2 |
| `app_user_roles` | 2 |
| `pending_customer_registrations` | 2 |
| `booking_admin_audit_logs` | 4 |

The lifecycle verifier passed migration, rejection-reason, audit-table, RLS, anonymous/authenticated denial, and service-role audit-access checks. The latest isolated PostgreSQL run passed all listed lifecycle checks, and a subsequent read-only public count check remained unchanged.

## Critical audit finding: pre-fix integration isolation

During the audit, comparison of the earlier pre-migration backup with the later backup showed that one **pre-fix** live integration run had written test data into the public database. The observed deltas included application customers, a booking, a payment, pending actions, a pending registration, and a role row. This was caused by the integration harness failing to prove that its requested temporary schema was active; it was not caused by migration 0005.

No records were deleted or “cleaned up” during this audit, in accordance with the preservation requirement. The current state is backed up. The harness now fails closed when the active schema does not match the generated temporary schema, and the complete live suite was rerun successfully with public isolation passing.

This requires operator review before production release because the affected records are preserved rather than silently removed. It is classified **Critical for release process**, even though the code defect has been fixed and the post-fix isolation test passed.

## Secret and privacy audit

Safe repository scans found no tracked values matching common Groq, Gemini, OpenAI, Supabase secret-key, bearer-token, or PostgreSQL-password patterns. No credentials were printed. `.gitignore` excludes environment files, secrets, databases, backups, runtime logs, caches, and virtual environments; the intentionally tracked trace sample remains the only tracked file under `logs/` and is sanitized.

The ignored `.env` was inspected only for variable names, not values. It contains provider configuration names but no service-role variable. Credentials must remain outside Git and must be rotated if any external history or deployment system reports exposure.

## UI and browser verification

The existing Chunk 8 Soft Mint/Emerald customer and admin polish was preserved. Code and AppTest coverage verified navigation, status rendering, guarded booking actions, audit presentation, and account-recovery routing.

A headless browser attempt did not reach a stable rendered page and produced no trustworthy screenshot. No screenshot is claimed. Manual browser verification remains required across desktop, tablet, and mobile widths.

## Performance observations

Measured live values available from this audit:

- Groq basic request: approximately **1,296 ms**.
- LangGraph policy scenario: approximately **2,692 ms**.
- LangGraph home-services scenario: approximately **2,660 ms**.
- LangGraph Roman Urdu scenario: approximately **2,764 ms**.

The live traces also showed provider rate limiting and one output-parser failure. No broad architectural performance rewrite was justified. Database lifecycle operations completed within the isolated integration run without timeout or transaction-integrity failure.

## Remaining issues by priority

### Critical

- Review the preserved public-database deltas from the pre-fix integration run and establish whether each row is a legitimate application record or test artifact. Do not delete records without an explicit, targeted cleanup approval.

### High

- Replace or correct the invalid configured Gemini credential if Gemini is part of the intended release; rerun live fallback verification.
- Re-run the complete live Groq workflow smoke during a rate-limit-safe window and investigate the parser failure if reproducible.

### Medium

- Complete authorized live Supabase Auth tests for verification, recovery, password reset, expiry, and logout without exhausting email limits.
- Complete genuine browser testing at desktop/tablet/mobile widths.

### Low

- Some historical reports and README sections describe earlier SQLite/default-provider phases. They were not rewritten wholesale because they document historical milestones; current architecture and this report identify the active PostgreSQL/Groq behavior.

## Manual release checklist

1. Sign in as a normal customer; verify email and complete/recover the profile.
2. Confirm a customer cannot open or invoke admin operations through direct navigation.
3. Search for a provider, create a booking with explicit confirmation, and verify `PENDING`.
4. Sign in as an authorized admin in a separate session; accept or reject with a reason.
5. Refresh the customer session and verify status/rejection reason without re-login.
6. Complete a confirmed booking; verify terminal transitions cannot be reopened.
7. Test cancellation and confirm the provider slot becomes available as policy allows.
8. Attempt a conflicting confirmation in two sessions; verify only one succeeds.
9. Verify simulated payment confirmation, spending limits, duplicate prevention, and ownership checks.
10. Review sanitized agent activity and persisted admin audit rows.
11. Verify logout, session expiration behavior, and mobile/tablet layout.
12. Review the preserved pre-fix integration data delta before deployment.

## Final verdict

**Ready with limitations.** Core automated regression, deterministic evaluation, backup verification, post-fix isolated PostgreSQL integration, authorization checks, and booking lifecycle checks pass. Deployment should wait for the Critical data-delta review, valid Gemini configuration or an explicit Groq-only release decision, a rate-limit-safe live Groq rerun, and authorized browser/Auth workflow verification.

## Addendum — critical data-delta investigation

This addendum records the subsequent read-only investigation requested before Chunk 10.

### Before/after counts

The comparison used the verified pre-test backup created at `2026-12-10T14:52:09Z` and a fresh read-only snapshot created at `2026-12-10T16:25:57Z`.

| Table | Before | After | Interpretation |
|---|---:|---:|---|
| `reference_customers` | 1,200 | 1,200 | unchanged; reference dataset protected |
| `app_customers` | 5 | 2 | four older profiles absent; one new profile present |
| `app_bookings` | 4 | 5 | one new booking; two existing statuses changed |
| `simulated_payments` | 1 | 2 | one new simulated payment |
| `app_user_roles` | 2 | 2 | one existing admin row unchanged; one customer role added while the same user’s prior customer role remained in the earlier backup |
| `pending_customer_registrations` | 1 | 2 | one completed registration added |
| `pending_actions` | 6 | 10 | four booking/payment confirmation actions added |
| `booking_status_overrides` | 0 | 3 | lifecycle overrides added for three bookings |
| `booking_admin_audit_logs` | 0 | 4 | four successful admin lifecycle audit rows added |
| `session_spend` | 1 | 2 | one new test session spend row |
| `session_context` | 10 | 10 | unchanged |
| `sahulat_schema_migrations` | 4 | 5 | expected migration 0005 application |

### Record-level assessment

The following records are present in the current read-only snapshot:

- `CAPP000007`, email `arishaarif767@gmail.com`, auth UUID ending `...e1687e8b`: a completed customer registration with a customer role. Its timestamp, personal test email, booking, payment, and `streamlit-*` session actions identify it as a live/manual test account, not a row generated by the isolated runner, which uses `example.test` addresses.
- `BAPP000005`: a new confirmed booking owned by `CAPP000007`.
- `TAPP000002`: the simulated payment for `BAPP000005`; it is not a real payment.
- Four new pending-action rows: three booking-confirmation actions and one simulated-wallet-charge action associated with the same auth UUID/session.
- Three booking-status overrides and four successful admin audit rows: existing bookings `BAPP000001` and `BAPP000002` were advanced through lifecycle states, and `BAPP000005` was confirmed. `BAPP000001` changed `Pending → Completed`; `BAPP000002` changed `Pending → Confirmed`; `BAPP000003` and `BAPP000004` remained pending.
- `CAPP000002` through `CAPP000005` were present in the pre-test backup but absent afterward. The backup comparison proves their absence, but does not prove that the integration test removed them. Their timestamps and lack of auth UUIDs indicate older incomplete/test profiles; they require separate explicit cleanup review and must not be deleted based on this audit.
- `app_user_roles` contains the existing admin UUID and the new customer UUID. No new admin role was observed, and no role escalation was observed.
- The database snapshot contains no Auth-user table export, and the normal application has no service-role key configured. Therefore the corresponding Supabase Auth account cannot be independently enumerated by this audit without introducing a privileged credential. The application-side profile/role linkage is verified; Auth deletion or recovery remains a separate authorized operation.

### Safe dry-run cleanup plan

No deletion or restoration was performed. A conservative dry-run candidate set is:

1. **Candidate test account:** `CAPP000007` and its explicitly linked auth UUID, pending-registration row, `BAPP000005`, `TAPP000002`, its four pending actions, its session-spend row, its booking-status override, and its related audit row. This candidate must be confirmed against the owner’s exact test-email list before any action.
2. **Separate review-only candidates:** `CAPP000002`–`CAPP000005`, because they disappeared between backups but are referenced by historical bookings. They are not included in the first cleanup candidate and must not be removed automatically.
3. **Protected records:** all 1,200 reference customers, the existing admin account/role, unrelated customer profiles, existing bookings/payments, and historical audit records remain protected.

If cleanup is approved later, the safe order is: create and verify a fresh backup; re-read and lock the candidate set; verify no protected/admin/reference linkage; remove only explicitly approved dependent application rows according to foreign-key order; use the official Supabase Auth Admin API for the approved auth UUID; then verify no orphaned rows and that fresh registration is possible. The operation should fail closed if the email, UUID, role, booking ownership, or backup hash differs from the approved dry-run.

### Isolation re-verification

The hardened runner was executed again with temporary schema `chunk4_test_67c4a3b29e2c`. All lifecycle, concurrency, payment, authorization, and `public_isolation` checks passed. A subsequent read-only public count query returned `app_customers=2`, `app_bookings=5`, `simulated_payments=2`, `pending_actions=10`, `app_user_roles=2`, `pending_customer_registrations=2`, and `booking_admin_audit_logs=4`, matching the snapshot. The current search-path assertion and fail-closed adapter guard prevent the previously observed recurrence.

### Groq-only verification

An explicit Groq-only run set all intent/chat/specialist providers to Groq, cleared the fallback provider, and unset the Gemini key for that process. Results: Groq basic **PASS** (928 ms), structured output **PASS**, tool call **PASS**; Gemini was **SKIPPED** because no key was configured. This verifies Groq-only operation is independent of the invalid Gemini credential.

The earlier mixed-provider live LangGraph smoke completed policy, home-services, and Roman Urdu scenarios. Health failed on an output-parser/provider response error; follow-up and topic-switch attempts failed due to rate limiting. Those failures were recorded in traces and are not represented as successful LLM behavior.

### Deployment assessment

The critical issue blocks an unconditional deployment approval because public test data and lifecycle mutations are preserved and their ownership must be confirmed. The code-level isolation defect is fixed and the post-fix isolation run passes. Deployment can proceed only after the operator reviews the dry-run candidate set, decides whether the preserved records are genuine or approved test artifacts, and either authorizes targeted cleanup or explicitly accepts retention.

## Final pre-deployment corrections

### Missing customer-profile investigation

The fresh verified snapshot was checked against both `app_customers` and `reference_customers`:

- `BAPP000001` → `CAPP000004`: **orphaned application-customer reference**.
- `BAPP000002` → `CAPP000004`: **orphaned application-customer reference**.
- `BAPP000003` → `CAPP000005`: **orphaned application-customer reference**.
- `BAPP000004` → `C00001`: valid reference-customer relationship.
- `BAPP000005` → `CAPP000007`: valid current application-customer relationship.
- `TAPP000001` → `BAPP000001`: payment-to-booking relationship exists, but its customer reference is indirectly orphaned through `CAPP000004`.
- `TAPP000002` → `BAPP000005`: valid current application-customer relationship.

The database currently enforces `simulated_payments.booking_id → app_bookings.booking_id`, but does not enforce `app_bookings.customer_id → app_customers/reference_customers` because bookings intentionally support both application and synthetic reference customers. This allowed missing application profiles to remain referenced without a database constraint violation.

No record was restored or modified. The safe recovery proposal is to first identify the original owners from a verified historical backup/Auth audit, then choose one explicitly approved path per booking: retain as historical/anonymized orphaned history, relink to a verified surviving customer only with proof of ownership, or archive through a separately approved migration. A customer-profile foreign key must not be added until the mixed reference-customer model is redesigned and approved. Existing bookings and payments remain protected.

### Healthcare parser correction

The earlier health failure was an `OutputParserException` during Groq intent classification. The provider returned a response that did not conform to the requested structured `Intent` schema; the failure occurred before health tools were invoked. It was not a health-tool authorization or dataset error.

The fix adds two bounded safeguards:

1. One strict structured-output retry with an explicit schema-only instruction.
2. If the same parser failure repeats, a conservative keyword route is used only for unambiguous health/home/policy terms. It never supplies booking fields, invokes a commit operation, or bypasses specialist validation. The circuit is kept usable because a parser mismatch is not treated as provider unavailability.

Regression coverage now includes the health parser recovery path. The live corrected Groq health checks passed:

- GP provider search in Clifton: completed; `search_providers` succeeded.
- Health availability for provider `P0008` on `2026-12-06`: completed; `check_availability` succeeded.
- GP appointment assistance: completed through the health specialist with bounded parser recovery.
- Missing-detail clarification is covered by specialist tests and the live appointment response path; no booking mutation was attempted.

### Controlled multi-turn verification

A sequential live Groq conversation passed without rate-limit events:

- Turn 1 searched GP providers in Clifton and returned health-provider data.
- Turn 2 asked about available slots using the prior specialist/context and completed without changing topic ownership or invoking an unauthorized tool.

Local tests continue to cover bounded history, short follow-ups, Roman Urdu context, and topic switching. Rate limiting remains an external free-tier limitation; the runtime records it and returns a bounded retry message without repeating sensitive transactions.

### Final provider configuration

The active `.env` and `.env.example` configuration were verified without printing secrets:

`LLM_PROVIDER=groq`, `INTENT_PROVIDER=groq`, `CHAT_PROVIDER=groq`, `SPECIALIST_PROVIDER=groq`, and an empty `FALLBACK_PROVIDER`.

An explicit Groq-only smoke test passed basic, structured, and tool-call requests while Gemini was unset. Gemini is therefore optional and disabled as a fallback for the current deployment.

### Final verification status

- Regression suite: **65 passed**.
- Python compilation: passed.
- Deterministic submission evaluation: **10/10**.
- Isolated PostgreSQL lifecycle/concurrency suite: passed, including `public_isolation`.
- Isolated safeguards: passed, including valid-customer booking creation, orphaned-booking read-only enforcement, and Admin Dashboard orphan labeling.
- Production counts after testing: unchanged from the verified current snapshot.
- No production records deleted, restored, or modified during these corrections.

The missing-profile/orphaned-booking issue remains a data-integrity limitation requiring an explicit recovery decision. It blocks unconditional deployment approval, but the temporary-schema isolation defect and healthcare parser failure have been corrected and verified.

## Historical orphan safeguards

The approved decision is to retain the orphaned records as historical data. Defensive safeguards now:

- Label bookings whose customer reference matches neither `app_customers` nor `reference_customers` as **Orphaned historical reference** in the authorized Admin Dashboard booking view.
- Force orphaned bookings into a read-only detail view; admin accept, reject, complete, and cancel operations return `historical_booking_read_only`.
- Reject simulated payments for orphaned bookings before confirmation or payment insertion.
- Preserve customer ownership checks so unrelated customers cannot claim or view those bookings.
- Require a valid current application or reference customer before creating a new booking.
- Keep the 1,200 reference customers and all existing bookings/payments unchanged.

The future enhancement is a deliberate customer-relationship redesign: define separate historical ownership semantics, reconcile Auth/profile identity, and then introduce approved relational constraints or an archival model. No arbitrary relinking or schema migration was performed.
