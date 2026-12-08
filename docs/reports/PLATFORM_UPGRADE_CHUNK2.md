# Platform Upgrade — Chunk 2 Results

## Provider architecture

`LLMOrchestratorAgent` remains the LangGraph entry point. Provider construction and selection are centralized in `app/llm_runtime.py`; intent classification and specialist execution use the configured provider without duplicating the graph. Groq is the recommended default, Gemini remains supported, and hybrid routing can assign providers per operation. Fallback is disabled unless `FALLBACK_PROVIDER` is explicitly configured and is limited to one secondary provider with a 30-second circuit cooldown.

The default Groq model is `openai/gpt-oss-20b`, selected because the current Groq documentation lists it for tool use and structured outputs. The model is configurable; the live model list is not hardcoded into the application.

## Configuration

```dotenv
LLM_PROVIDER=groq
GROQ_API_KEY=<groq-secret>
GROQ_MODEL=openai/gpt-oss-20b
GOOGLE_API_KEY=<google-secret>
GEMINI_MODEL=gemini-2.5-flash
INTENT_PROVIDER=groq
CHAT_PROVIDER=groq
SPECIALIST_PROVIDER=groq
FALLBACK_PROVIDER=
LLM_TIMEOUT_SECONDS=25
LLM_OVERALL_TIMEOUT_SECONDS=45
LLM_MAX_RETRIES=0
LLM_MAX_TOOL_ROUNDS=2
```

Groq-only mode requires no Google key. Gemini-only mode requires no Groq key. Hybrid mode is enabled with `LLM_PROVIDER=hybrid` plus explicit per-operation provider settings. Streamlit Cloud Secrets use the same names. `.env` remains ignored and was not overwritten.

## Live verification

Executed with network access using the local configured credentials, without printing them:

- Groq basic conversational request: passed, 936 ms.
- Groq structured output: passed.
- Groq actual tool-call generation: passed.
- Groq complete policy LangGraph request: passed; 3 LLM invocations, 1 tool call, 1,727 ms measured inside the request metrics.
- Groq home-services clarification: passed after one bounded structured-output recovery; 3 LLM invocations.
- Groq health specialist clarification: passed; 2 LLM invocations.
- Gemini independent request: failed with `DeadlineExceeded: 504 Deadline expired before operation could complete`, consistent with the prior connectivity findings.

These are live smoke results, not a statistically significant benchmark. The Groq model-list endpoint was not called by the smoke script because model selection is configured through the provider SDK and the selected model was verified by successful live requests. Run `python scripts/verify_llm_providers.py` to repeat the basic, structured, and tool-call checks.

## Regression and reliability tests

The provider configuration, conversation, caching, timeout/error, deterministic tool, guardrail, tracing, specialist, orchestrator, customer, and Streamlit AppTest suites pass locally: 46 tests passed. Streamlit tests isolate local credentials so they never make live calls. Existing deterministic evaluation remains separate and was not overwritten.

The request metrics now include primary/actual provider, model, intent duration, specialist duration, tool duration, total duration, LLM invocation count, tool-call count, bounded recovery/fallback count, retry count, timeout/rate-limit counts, and execution status. Customer-facing failures are generic and actionable; provider details remain in sanitized Agent Activity tracing.

## Limitations

Token-level response streaming is not claimed. The UI streams execution progress labels while the provider call completes. Gemini remains unhealthy in the tested environment, so Gemini fallback was not live-verified. The fallback path is covered by configuration and bounded runtime logic but requires both credentials and a reachable secondary provider for live validation.
