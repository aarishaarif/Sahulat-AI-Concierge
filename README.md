# Sahulat AI Concierge

Sahulat is a data-backed, safety-conscious service concierge for home services, health appointments, and policy support. It combines a Streamlit customer experience with Gemini/LangGraph routing, restricted specialist tools, SQLite persistence, and deterministic confirmation guardrails.

## Problem and solution

Customers often have to search across disconnected providers, repeat information, and navigate unclear booking and cancellation rules. Sahulat gives them one calm interface to discover real providers, check availability, ask FAQ-grounded questions, and complete guarded bookings.

## Implemented features

- Home and health service discovery from the supplied CSV data pack.
- Provider, area, price, rating, and availability lookup without fabricated records.
- Guided booking, review, explicit confirmation, cancellation, and simulated payment.
- Customer registration with optional email/phone and duplicate detection.
- Session context for area/language and conversation memory for the deterministic orchestrator.
- Gemini intent classification and LangGraph specialist tool calling when configured.
- Home Services, Health Appointments, and Policy & Support specialists.
- Ownership validation, provider/service relationship checks, quote checks, spend limits, duplicate-payment protection, and prompt-injection/privacy refusal.
- Sanitized JSONL execution tracing and an in-app Agent Activity panel.
- Persistent chat input with bounded multi-turn Gemini context, topic switching, Roman Urdu follow-ups, and a New Chat reset.

## Technology and architecture

Python, Streamlit, Pandas, SQLite, LangGraph, LangChain Core, `langchain-google-genai`, Pydantic, and the supplied CSV/XLSX/JSON data pack. The actual architecture is documented in [docs/diagrams/ARCHITECTURE.md](docs/diagrams/ARCHITECTURE.md), with rendered [SVG](docs/diagrams/ARCHITECTURE.svg) and [PNG](docs/diagrams/ARCHITECTURE.png) diagrams.

The live AI path is:

`Customer → Streamlit → Gemini structured intent → LangGraph → specialist → allow-listed tool → deterministic backend/guardrail → response`

The original deterministic `OrchestratorAgent` remains available for regression evaluation and is the source of truth for business rules. Gemini never receives direct commit authority for booking, cancellation, or payment.

## Repository layout

```text
streamlit_app.py                 Streamlit entry point
app/                             agents, tools, guardrails, LLM graph, tracing
Sahulat_Data_Pack/               supplied clean and messy datasets
tests/                           deterministic and Streamlit AppTest coverage
scripts/                         smoke, evaluation, trace, and asset generators
evaluation/results.json          isolated 10-scenario evaluation output
docs/                            reports, diagrams, reference notes, presentation material
logs/TRACE_SAMPLE.jsonl          genuine sanitized trace sample
docs/reference/                  customer access, data notes, and guardrail notes
```

The root-level planning and source notes are retained because their provenance is uncertain and they document the supplied task context. Generated Python caches are excluded from submission.

## Installation and configuration

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Set `GOOGLE_API_KEY` to a real key only in the local, ignored `.env` file. Configure `GEMINI_MODEL`, `GEMINI_TEMPERATURE`, and `GEMINI_MAX_TOOL_ROUNDS` as needed. The default model in `.env.example` must be verified against the account before a live demo.

## Run the application

```bash
streamlit run streamlit_app.py
```

Customer ID access is a simplified hackathon demonstration mechanism, not production authentication. It does not provide passwords, OTP, ownership proof, or email verification.

## Test and evaluation

```bash
pytest -q
python scripts/smoke_test.py
python scripts/run_submission_evaluation.py
```

The current deterministic regression suite reports 41 passed and 1 skipped optional LangChain-runtime test, including home/health/Roman Urdu follow-up context, topic switching, chat-input persistence, and bounded conversation-history coverage. The isolated submission evaluation passes 10/10 scenarios (100%): routing to all three specialists, missing information, unconfirmed booking, confirmed booking, spending-limit rejection, ownership-protected cancellation, Roman Urdu routing, and unsafe-request refusal. See [evaluation/results.json](evaluation/results.json) and [docs/reports/EVALUATION_REPORT.md](docs/reports/EVALUATION_REPORT.md).

This is not a live Gemini pass-rate claim. Live Gemini verification requires installed LLM dependencies, a valid API key, network access, model availability, and quota. The local AppTest verifies the explicit configuration-error path when Gemini is unavailable.

## Security and guardrails

- `.env` and local databases are ignored; `.env.example` contains placeholders only.
- Supplied CSV files are read-only. App-created state is persisted in SQLite.
- Sensitive actions require an exact pending action, session match, payload match, and explicit confirmation.
- Booking ownership, availability, quote bounds, spending limits, and duplicate payments are enforced by deterministic tools.
- Trace records redact message content, PII-like values, credentials, and long strings; hidden model reasoning is not displayed.
- Payments are simulated and never move real money.

## Documentation and disclosure

- [One-page synopsis](docs/reports/SYNOPSIS.md)
- [Evaluation report](docs/reports/EVALUATION_REPORT.md)
- [Final audit](docs/reports/FINAL_AUDIT.md)
- [Presentation content](docs/presentation/PRESENTATION_CONTENT.md)
- [Demo script](docs/presentation/DEMO_SCRIPT.md)
- [Viva preparation](docs/presentation/VIVA_PREPARATION.md)
- [Customer access notes](docs/reference/CUSTOMER_ACCESS.md)
- [Data notes](docs/reference/DATA_NOTES.md)
- [Guardrail notes](docs/reference/GUARDRAILS.md)

AI coding assistance was used for implementation refinement, repository documentation, test orchestration, and audit preparation. All claims in the submission documents are based on inspected source code or executed local tests; live Gemini and browser verification are explicitly distinguished.

## Current limitations and future work

Production authentication, deployment configuration, live-model observability, and a real payment provider are outside this hackathon implementation. Future work should add secure identity, role-based authorization, deployment secrets management, model evaluation with a configured Gemini account, and accessibility/browser automation testing.
