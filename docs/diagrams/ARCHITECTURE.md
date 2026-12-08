# Architecture

The diagram reflects the two real execution paths in the repository:

1. The Streamlit UI calls deterministic tools directly for customer access, service search, provider details, availability, booking, payment, and cancellation.
2. The AI Concierge uses `LLMOrchestratorAgent` in `app/llm_graph.py`: the configured provider performs structured intent classification, LangGraph invokes the specialist node, and the selected provider may call only allow-listed search, availability, policy, or prepare-confirmation tools. `app/llm_runtime.py` caches clients and controls optional bounded fallback between Groq and Gemini.

In both paths, SQLite-backed deterministic guardrails remain the commit boundary. The model cannot directly create a booking, cancel a booking, or charge a payment.

![Sahulat architecture](ARCHITECTURE.png)

Source: [ARCHITECTURE.svg](ARCHITECTURE.svg). Primary implementation references: `streamlit_app.py`, `app/llm_graph.py`, `app/llm_runtime.py`, `app/llm_config.py`, `app/orchestrator.py`, `app/specialist_agents.py`, `app/tools.py`, `app/guardrails.py`, and `app/tracing.py`.
