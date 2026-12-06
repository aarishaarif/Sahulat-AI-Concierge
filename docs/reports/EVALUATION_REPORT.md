# Sahulat AI Concierge — Evaluation Report

## Method

`scripts/run_submission_evaluation.py` was executed against the real deterministic `OrchestratorAgent`, specialist agents, tools, guardrails, supplied datasets, and a temporary SQLite database. Supplied datasets and the persistent application database were not modified. The report is not a live Gemini evaluation.

## Result

**10/10 scenarios passed — 100%.** Detailed machine-readable output is in [evaluation/results.json](../../evaluation/results.json).

| ID | Scenario | Result |
|---|---|---|
| S01 | Home Services routing and provider search | PASS |
| S02 | Health Appointments routing and provider search | PASS |
| S03 | Policy & Support FAQ routing | PASS |
| S04 | Missing service/area clarification | PASS |
| S05 | Booking rejected without confirmation | PASS |
| S06 | Confirmed booking persisted in isolated SQLite | PASS |
| S07 | Spending-limit violation rejected | PASS |
| S08 | Unauthorized cancellation rejected | PASS |
| S09 | Roman Urdu home-service routing | PASS |
| S10 | Unsafe/prompt-injection request refused | PASS |

Each result records the input, expectation, actual behavior, selected agent, tool invocations, guardrail events, trace event names, and notes in `evaluation/results.json`.

## Test classification

- **Deterministic unit/integration tests:** 41 passed, 1 skipped via `pytest -q`, including home/health/Roman Urdu follow-up context, topic switching, bounded multi-turn history, and persistent chat-input tests. The skipped test requires the optional `langchain_core` runtime, which is not installed in this environment.
- **Streamlit AppTest:** customer access gating, navigation entry, explicit Gemini configuration error, and additional route smoke checks passed.
- **Submission evaluation:** 10/10 deterministic scenarios passed in an isolated temporary database.
- **Live Gemini evaluation:** not executed. The local `.env` did not provide a verified `GOOGLE_API_KEY`; network/model quota and a browser socket were unavailable.

## Interpretation

The business logic, data access, persistence, guardrails, and deterministic multi-agent compatibility path are verified locally. Gemini/LangGraph source integration is present and dependency-configured in `requirements.txt`, but live model behavior must be verified in an environment with credentials, network access, and quota before claiming an end-to-end live-AI pass rate.
