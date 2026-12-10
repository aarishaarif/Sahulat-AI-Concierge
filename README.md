# Sahulat AI Concierge

Sahulat is a portfolio-ready AI service concierge for home services, health appointments, and policy support. The platform combines a Streamlit customer portal, protected admin operations, LangGraph orchestration, Groq structured tool calling, Supabase Auth, and PostgreSQL-backed deterministic guardrails.

The project began as a hackathon data-and-agent prototype and was hardened through ten upgrade chunks into a secure service-management platform. Historical datasets and evaluation evidence are preserved.

## Implemented platform

- LangGraph routing across Home Services, Health Appointments, and Policy & Support specialists.
- Groq-primary structured intent classification, dynamic allow-listed tool calling, bounded memory, follow-ups, topic switching, and Roman Urdu support.
- Optional Gemini integration; disabled as a fallback in the current Groq-only deployment.
- Customer registration, Supabase email/password authentication, verification, profile completion, password reset, refresh, and logout.
- Customer portal for discovery, availability, explicit booking confirmation, My Bookings, simulated payments, and cancellation.
- Protected Admin Dashboard with live KPIs, booking management, customers, providers, simulated payments, agent activity, audit logs, and settings.
- Booking lifecycle: `Pending → Confirmed → Completed`, with `Rejected` and `Cancelled` terminal paths.
- Supabase PostgreSQL persistence, versioned migrations, row-level policies, atomic status changes, slot conflict protection, and audit records.
- Deterministic guardrails for confirmation, ownership, provider/service relationships, prices, spending limits, duplicate payments, unsafe requests, and historical orphan protection.
- Sanitized JSONL tracing for provider, latency, tool-call, failure, fallback, and admin-access metadata.

The model never receives direct commit authority. Deterministic tools and PostgreSQL transactions remain the final commit boundary.

## Architecture

\`\`\`text
Customer/Admin browser
        │
        ▼
Streamlit portals ── Supabase Auth ── server-side ownership/admin checks
        │
        ▼
LangGraph orchestrator ── provider-neutral runtime ── Groq primary
        │                                      └──── Gemini optional
        ├── Home Services specialist
        ├── Health Appointments specialist
        └── Policy & Support specialist
                         │
                         ▼
                 allow-listed Python tools
                         │
          Pandas datasets + deterministic guardrails
                         │
                         ▼
              Supabase PostgreSQL + audit logs
\`\`\`

See the [Mermaid architecture source](docs/diagrams/ARCHITECTURE.md) and [PNG diagram](docs/diagrams/ARCHITECTURE.png).

## Technology stack

Python, Streamlit, LangGraph, LangChain Core, Groq, optional Gemini, Pydantic, Pandas, Supabase Auth, PostgreSQL via psycopg 3, SQLite compatibility, unittest, Streamlit AppTest, and the supplied CSV/XLSX/JSON/Markdown data pack.

## Repository structure

\`\`\`text
streamlit_app.py                 Streamlit entry point
app/                             Auth, agents, tools, graph, DB, tracing
Sahulat_Data_Pack/               Supplied clean and messy datasets
supabase/migrations/             Versioned PostgreSQL migrations 0001–0005
scripts/                         Backup, migration, provisioning, evaluation, smoke tools
tests/                           Regression, AppTest, guardrail, auth, and DB tests
evaluation/                      Deterministic evaluation output
docs/diagrams/                   Mermaid source and PNG architecture render
docs/database/                   Schema reference and migration notes
docs/reference/                  Access, data, and guardrail notes
docs/reports/                    Historical chunks and final release reports
logs/TRACE_SAMPLE.jsonl          Sanitized tracked trace sample
.backups/                        Local verified backups; ignored by Git
\`\`\`

## Installation

\`\`\`bash
git clone <repository-url>
cd sahulat-concierge
python -m venv .venv
source .venv/bin/activate                 # Windows: .venv\\Scripts\\activate
pip install -r requirements.txt
cp .env.example .env
streamlit run streamlit_app.py
\`\`\`

Leave `DB_BACKEND=sqlite` for local development. Production uses `DB_BACKEND=postgres` with the existing Supabase project. The normal customer runtime does not require `SUPABASE_SERVICE_ROLE_KEY`.

## Deployment configuration

Recommended Streamlit Cloud settings:

\`\`\`dotenv
LLM_PROVIDER=groq
INTENT_PROVIDER=groq
CHAT_PROVIDER=groq
SPECIALIST_PROVIDER=groq
FALLBACK_PROVIDER=
GROQ_MODEL=openai/gpt-oss-20b
DB_BACKEND=postgres
\`\`\`

Supported Streamlit Secrets:

| Secret | Purpose |
|---|---|
| `GROQ_API_KEY` | Primary provider credential |
| `GROQ_MODEL` | Groq model |
| `DATABASE_URL` | TLS PostgreSQL connection string |
| `SUPABASE_URL` | Existing project URL |
| `SUPABASE_PUBLISHABLE_KEY` | Customer Auth client key |
| `APP_BASE_URL` | Deployment URL used for redirect configuration |
| `LLM_TIMEOUT_SECONDS` | Per-provider timeout |
| `LLM_OVERALL_TIMEOUT_SECONDS` | Whole-request deadline |
| `LLM_MAX_RETRIES` | Bounded retry count |
| `LLM_MAX_TOOL_ROUNDS` | Specialist tool-call bound |
| `DB_CONNECT_TIMEOUT_SECONDS` | DB connection timeout |
| `GOOGLE_API_KEY` / `GEMINI_MODEL` | Optional Gemini capability only |

Use TOML in Streamlit Cloud:

\`\`\`toml
LLM_PROVIDER = "groq"
INTENT_PROVIDER = "groq"
CHAT_PROVIDER = "groq"
SPECIALIST_PROVIDER = "groq"
FALLBACK_PROVIDER = ""
GROQ_API_KEY = "<stored-secret>"
GROQ_MODEL = "openai/gpt-oss-20b"
DB_BACKEND = "postgres"
DATABASE_URL = "<stored-tls-connection-string>"
SUPABASE_URL = "https://<project>.supabase.co"
SUPABASE_PUBLISHABLE_KEY = "<stored-publishable-key>"
APP_BASE_URL = "https://<streamlit-app>.streamlit.app"
\`\`\`

Never commit real credentials, backups, databases, or runtime logs. Do not add the service-role key to the customer deployment.

## Supabase configuration

Use the existing project; do not reset or recreate its database. In **Authentication → URL Configuration** set:

- **Site URL:** `https://<streamlit-app>.streamlit.app`
- **Redirect URLs:** the exact deployed URL and `http://localhost:8501` for local testing.
- Add an exact custom HTTPS domain only when one is actually deployed.

The app exchanges the Supabase PKCE `code` query parameter through its existing callback handler. Keep email verification enabled and preserve the existing two-emails-per-hour limit. Do not use wildcard redirects.

### First administrator

Admin registration is never public. In a trusted operator environment:

\`\`\`bash
export SUPABASE_URL="https://<project>.supabase.co"
export SUPABASE_SERVICE_ROLE_KEY="<operator-only-secret>"
python scripts/provision_admin.py --user-id <verified-supabase-auth-uuid>
\`\`\`

Create and verify the account normally, obtain its UUID through trusted tooling, then run the script. Never expose the service-role key to Streamlit, GitHub, logs, or browsers.

## Database operations

Migrations are under `supabase/migrations/` and are never applied automatically. Migration 0005 is already applied. Before any future production migration, create and verify a permanent backup, run a dry-run, obtain explicit approval, apply through the operator script, and re-run lifecycle verification. Local backups in `.backups/` are preserved and ignored by Git.

## Testing and evaluation

\`\`\`bash
./.venv/bin/python -m unittest discover -s tests -t .
./.venv/bin/python scripts/run_submission_evaluation.py
./.venv/bin/python scripts/run_postgres_integration.py
./.venv/bin/python scripts/verify_llm_providers.py
./.venv/bin/python -m py_compile app/*.py scripts/*.py tests/*.py streamlit_app.py
git diff --check
\`\`\`

Latest verified results:

- **68 automated regression tests passed.**
- **10/10 deterministic evaluation scenarios passed.** This measures deterministic routing and guardrails, not general LLM accuracy.
- Isolated PostgreSQL lifecycle, concurrency, payment, authorization, audit, and temporary-schema isolation checks passed.
- Live Groq basic, structured-output, tool-call, and all three specialist-agent checks passed in controlled runs.
- Healthcare parser recovery and sequential multi-turn follow-up passed.
- Production counts remained unchanged during isolated integration testing.

Historical hackathon results remain separate in [EVALUATION_REPORT.md](docs/reports/EVALUATION_REPORT.md).

## Security and known limitations

- Supabase Auth identity and `app_user_roles` are checked server-side.
- Customer ownership, exact confirmations, quote bounds, spending limits, slot conflicts, and lifecycle transitions are enforced deterministically.
- Historical orphaned bookings are labeled read-only and cannot authorize payments or lifecycle mutations.
- Payments are simulated only.
- Backups, `.env`, databases, caches, and runtime logs are ignored by Git; the tracked trace sample is sanitized.
- Gemini is optional and disabled as fallback in the current deployment.
- Auth email delivery still follows the two-emails-per-hour limit.
- Three historical bookings reference missing application customer profiles. They are preserved and restricted; future customer-relationship redesign is required before stronger relational constraints.
- Browser screenshot capture was unavailable during the final audit; use the manual checklist for release evidence.

## Manual deployment smoke test

1. Load the deployed URL and verify the customer landing page.
2. Register one disposable verified customer without repeated email requests.
3. Sign in, complete the profile, search a service, and inspect availability.
4. Prepare and explicitly confirm a booking; verify `Pending`.
5. Verify simulated payment confirmation, quote limits, and ownership.
6. Refresh My Bookings and confirm status visibility.
7. Sign in as an approved admin; verify live KPIs and booking records.
8. Review sanitized Agent Activity and audit rows.
9. Verify a normal customer cannot direct-navigate into admin operations.
10. Log out and verify protected pages are inaccessible.
11. Check desktop, tablet, and mobile layouts.

## Future enhancements — not implemented

Provider Dashboard, provider onboarding, custom SMTP, Google Sign-In, email/SMS notifications, realtime booking updates, real payments/refunds, RAG/Qdrant, additional AI agents, and customer relationship schema redesign.

## GitHub merge and rollback

No commit, push, merge, or redeploy is performed automatically. After review:

\`\`\`bash
git status
git diff --check
git add README.md docs app scripts tests .env.example .gitignore
git commit -m "Prepare final Sahulat platform release"
git push origin <feature-branch>
gh pr create --base main --head <feature-branch> --title "Prepare final Sahulat platform release"
\`\`\`

Merge only after CI, review, secret scanning, and deployment smoke checks pass. Roll back the app by redeploying the previous approved Git commit in Streamlit Cloud. Never reset the database; database rollback requires a separately approved, verified backup procedure.

## Final documentation

- [Documentation index](docs/README.md)
- [Chunk 9 audit](docs/reports/PLATFORM_UPGRADE_CHUNK9.md)
- [Chunk 10 completion report](docs/reports/PLATFORM_UPGRADE_CHUNK10.md)
- [Final architecture](docs/diagrams/ARCHITECTURE.md)
- [Database reference](docs/database/README.md)
- [Customer access](docs/reference/CUSTOMER_ACCESS.md)
- [Guardrails](docs/reference/GUARDRAILS.md)
- [Data notes](docs/reference/DATA_NOTES.md)
