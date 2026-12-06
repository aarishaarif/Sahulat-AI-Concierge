# FemHack 2026 Presentation Content

## Slide 1 — Title

**Sahulat AI Concierge**  
Intelligent Multi-Agent Service Assistant  
FemHack 2026 · [Participant/team]

## Slide 2 — Problem Statement

- Local service discovery is fragmented.
- Customers repeat service, area, and appointment details.
- Policies and cancellation rules are hard to understand.
- Sensitive bookings and payments need clear user control.

## Slide 3 — Proposed Solution

Sahulat provides one conversational and visual concierge for home services, health appointments, and policy support. It searches real supplied data, checks availability, carries context forward, and turns sensitive actions into explicit review-and-confirm steps.

## Slide 4 — System Architecture

Customer → Streamlit → Gemini intent classification → LangGraph → Home Services / Health / Policy specialist → allow-listed tools → deterministic guardrails → CSV/SQLite state and sanitized traces.

Use `docs/diagrams/ARCHITECTURE.png` as the visual.

## Slide 5 — Core Features

- Soft Mint responsive service experience.
- Real providers, prices, areas, and availability.
- Registration, session state, booking, cancellation, and simulated payments.
- FAQ-grounded support and Roman Urdu deterministic routing.
- Agent Activity panel with redacted execution events.

## Slide 6 — Safety and Guardrails

- Exact pending action and explicit confirmation.
- Session, payload, ownership, provider/service, availability, and quote validation.
- Configurable session spending limit and duplicate-payment protection.
- Prompt-injection, unsafe-request, and other-customer privacy refusal.
- No real money movement; no hidden model reasoning in traces.

## Slide 7 — Evaluation and Results

- Existing automated regression suite: **36/36 passed**.
- Isolated submission evaluation: **10/10 passed (100%)**.
- Covered routing, clarification, booking confirmation, spend limits, ownership, Roman Urdu, and unsafe requests.
- Live Gemini evaluation is a documented pending verification, not an overstated result.

## Slide 8 — Conclusion and Future Scope

Sahulat demonstrates an explainable and guarded multi-agent service journey. Future scope: production authentication, deployed secrets/observability, live model monitoring, accessibility/browser automation, and a real payment integration.
