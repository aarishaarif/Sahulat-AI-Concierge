# Viva Preparation

## What problem does Sahulat solve?

It unifies local service discovery, health appointment discovery, policy support, and guarded booking in one customer experience. The UI is in `streamlit_app.py` and business operations are in `app/tools.py`.

## How is the multi-agent architecture implemented?

The deterministic compatibility path is `app/orchestrator.py` → `app/specialist_agents.py` → allow-listed functions in `app/tools.py`. The live AI path is `app/llm_graph.py`: Gemini classifies the request, LangGraph runs the specialist node, and the specialist can invoke only wrapped tools.

## What does the orchestrator do?

It identifies service, area, date, policy signals, and stored session context; chooses exactly one specialist or asks for clarification; records handoff events; and returns the specialist result. See `OrchestratorAgent.handle`.

## What are the specialist responsibilities?

`HomeServicesAgent` searches home providers, availability, and guarded booking/cancellation tools. `HealthAppointmentsAgent` restricts service category to Health and does not diagnose or prescribe. `PolicySupportAgent` answers only through the supplied FAQ retrieval tool and recommends support when the FAQ is silent.

## How is Gemini used?

`LLMOrchestratorAgent` uses `ChatGoogleGenerativeAI` through `langchain-google-genai`. Structured output chooses one of `home_services`, `health_appointments`, `policy_support`, `clarification`, or `refusal`; the next graph node binds restricted tools. It cannot directly commit a booking, cancellation, or payment.

## Why LangGraph?

`StateGraph` makes the classify → specialist → end workflow explicit and keeps request state, tool results, pending actions, and active customer context together. This is implemented in `app/llm_graph.py`.

## How are state and memory handled?

Streamlit session state carries UI page, selected category/service/provider, pending actions, messages, and active customer ID. The deterministic orchestrator stores limited session context such as area and preferred language in SQLite through `save_session_context`/`retrieve_session_context`. Email is intentionally not stored in context.

## How is data organized?

`Sahulat_Data_Pack/clean` contains customers, services, providers, availability, bookings, payments, reviews, and the policy FAQ. `app/config.py` anchors all paths to the repository root. Supplied CSVs are read-only; app-created records go to `.sahulat_tools.sqlite3`.

## How do guardrails work?

Sensitive actions create a pending action with a session, action type, exact payload, and user-visible summary. `confirm_pending_action` accepts only clear affirmative text, and the final tool verifies session, action type, payload, ownership, quote, availability, and confirmation state. `app/guardrails.py` is the central implementation.

## How are payments handled?

`simulate_wallet_charge` records simulated payments only. It checks explicit confirmation, booking ownership, quote bounds, duplicate payment, and the configurable session spend limit. No real money is moved.

## How is execution traced?

`app/tracing.py` writes structured JSONL events with timestamps, event IDs, hashed session references, tool names, and safe metadata. Sensitive keys and long values are redacted. The UI exposes sanitized events in the Agent Activity expander.

## What tests were run?

`pytest -q` passed 36/36. `scripts/run_submission_evaluation.py` passed 10/10 deterministic scenarios using an isolated SQLite database. Live Gemini was not claimed because credentials/network/model quota were unavailable.

## What are the limitations?

Customer-ID access is not production authentication. Payments are simulated. Live Gemini depends on external configuration. Browser screenshots and socket-based Streamlit inspection were blocked in this sandbox. Production work would add secure identity, deployment secrets, model monitoring, accessibility testing, and real payments.

## How would this scale?

Keep the tool contracts and guardrail boundary stable, move SQLite to a managed transactional database, add proper identity and role-based authorization, add structured observability/metrics, and run a versioned live-model evaluation suite before changing prompts or models.
