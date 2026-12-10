# Sahulat AI Concierge — Final Architecture

This diagram reflects the implemented runtime. Groq is the configured primary provider; Gemini is optional and fallback is disabled in the current deployment configuration.

```mermaid
flowchart LR
    C[Customer browser] --> CP[Customer Portal\nStreamlit]
    A[Admin browser] --> AD[Admin Dashboard\nStreamlit]

    CP --> AUTH[Supabase Auth\nemail verification + sessions]
    AD --> AUTH
    AUTH --> AZ[Server-side authorization\ncustomer ownership + admin role]

    CP --> ORCH[LangGraph orchestrator\nintent classification → specialist → response]
    ORCH --> RT[Provider-neutral LLM runtime\ntimeouts · circuit state · bounded recovery]
    RT --> G[Groq\nprimary provider]
    RT -. optional, disabled fallback .-> GE[Gemini\noptional provider]
    ORCH --> SP[Home Services specialist]
    ORCH --> HA[Health Appointments specialist]
    ORCH --> PS[Policy & Support specialist]
    SP --> TOOLS[Allow-listed Python tools]
    HA --> TOOLS
    PS --> TOOLS

    TOOLS --> DATA[Pandas + read-only reference datasets\nproviders · services · availability · FAQ]
    TOOLS --> GUARD[Deterministic guardrails\nconfirmation · ownership · quote · spend · safety]
    GUARD --> DB[(Supabase PostgreSQL\ncustomers · bookings · payments · roles)]
    AZ --> DB
    AD --> DB
    DB --> LIFE[Booking lifecycle\nPending → Confirmed → Completed\nRejected / Cancelled terminal paths]
    DB --> AUDIT[Admin audit logs]
    ORCH --> TRACE[Sanitized execution tracing\nAgent Activity panel]
    AD --> AUDIT

    LOCAL[SQLite compatibility\nlocal tests / rollback only] -.-> TOOLS
```

![Sahulat final architecture](ARCHITECTURE.png)

Rendered artifact: [PNG](ARCHITECTURE.png).

## Runtime boundaries

- Supabase Auth establishes identity; `app_user_roles` authorizes administrators server-side.
- The AI runtime may classify intent and call allow-listed read/prepare tools, but it cannot directly commit bookings, cancellations, status changes, or payments.
- Deterministic tools and PostgreSQL transactions remain the commit boundary.
- Historical orphaned bookings are retained and marked read-only; they cannot authorize payments or lifecycle mutations.
- SQLite is retained for local tests and rollback compatibility, not as the production deployment backend.
