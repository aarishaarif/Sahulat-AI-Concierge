# Sahulat Guardrails

Sensitive actions use a pending-action record in SQLite:

1. The application prepares an action and receives a clear summary.
2. The user explicitly confirms that exact summary with `yes` or `confirm`.
3. The tool verifies the session, action type, and complete payload.
4. The confirmation is consumed after a successful booking, cancellation, or simulated payment.

A confirmation for one action cannot authorize a changed amount, provider, slot, booking, or action type. Calling a sensitive tool with only `confirmed=True` is not sufficient.

The default per-session simulated-spend limit is **PKR 10,000**. The application can configure it with:

```text
SAHULAT_SESSION_SPEND_LIMIT_PKR=10000
```

The environment variable is read by the application guardrail layer. Invalid or non-positive values fall back to PKR 10,000. Payments remain simulations and never move real money.

Guardrail behavior also includes ownership checks, no source-CSV mutation, no PII in trace events, confirmation for cancellation, and refusal of unsafe, out-of-scope, prompt-injection, and other-customer privacy requests.

