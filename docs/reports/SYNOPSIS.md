# Sahulat AI Concierge — Project Synopsis

**Participant:** [Participant name]  
**Institution/team:** [Institution or team name]  
**Event:** FemHack 2026 AI & Data Science Hackathon

## Problem

Customers need a trustworthy way to discover local home and health services, compare real providers, understand policies, and complete bookings without repeatedly re-entering information or losing control of sensitive actions.

## Proposed solution and objectives

Sahulat is a Streamlit service concierge that combines data-backed provider tools, Gemini/LangGraph multi-agent routing, conversation context, SQLite persistence, and deterministic guardrails. Its objectives are to make service discovery simple, carry customer context across a booking journey, answer policy questions from the supplied FAQ, and make booking/payment actions explicit and auditable.

## Architecture and technology

Gemini classifies requests and selects tools through LangGraph. The Orchestrator routes to Home Services, Health Appointments, or Policy & Support specialists. Pandas reads the supplied CSV data pack; SQLite stores app-created customers, bookings, payments, session context, and pending confirmations; sanitized JSONL tracing exposes execution metadata without hidden reasoning or PII.

## Implemented features

Customer registration and demo access, responsive Soft Mint Streamlit UI, category/service/provider selection, real availability, booking review and confirmation, cancellation, simulated payments, ownership validation, quote and spending limits, duplicate-action protection, FAQ retrieval, Roman Urdu deterministic routing, and an Agent Activity trace panel.

## Evaluation and conclusion

The isolated deterministic submission suite passed **10/10 scenarios (100%)**, while the existing automated regression suite reported **41 passed and 1 optional runtime test skipped**. The result covers specialist routing, clarification, booking confirmation, spending and ownership guardrails, Roman Urdu, unsafe requests, bounded conversation history, topic switching, and persistent chat input. Live Gemini execution was not claimed because the local environment lacked a verified `GOOGLE_API_KEY`, network access, and a runnable Streamlit socket. The project is submission-ready with these limitations documented.
