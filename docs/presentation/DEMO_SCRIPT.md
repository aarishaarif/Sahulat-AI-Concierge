# Three-Minute Demo Script

## 0:00–0:20 — Introduction

“Sahulat is a service concierge for home services, health appointments, and policy support. The key idea is that AI helps with routing and discovery, while deterministic tools remain responsible for real business actions.”

## 0:20–0:45 — Customer access and home

Enter a supplied demo customer ID. Show the Soft Mint home page and explain the direct Health Appointments and Home Services entry points. Mention that customer-ID access is a hackathon demo mechanism, not production authentication.

## 0:45–1:15 — Service discovery

Open Home Services. Choose a service and area. Show provider names, rating, verification, price range, and actual search results. Open provider details, then return with Back to demonstrate preserved context.

## 1:15–1:45 — AI Concierge

Open AI Concierge and enter “Find an electrician near me” or “What is the refund policy?” Show the loading state, specialist handoff, and Agent Activity expander. Explain that the live Gemini path uses structured intent plus LangGraph tool calling when configured.

## 1:45–2:20 — Booking and guardrails

Book a provider, select a real available slot, review the quote, and show the pending confirmation summary. Confirm only after reviewing it. Show the booking reference and My Bookings. If time permits, prepare simulated payment and show the explicit confirmation boundary.

## 2:20–2:45 — Safety and persistence

Explain that ownership, availability, quote, duplicate-payment, and spending-limit checks happen in deterministic SQLite-backed tools. Show the sanitized Agent Activity trace; do not expose private data or hidden reasoning.

## 2:45–3:00 — Results and close

“The deterministic regression suite passes 36 out of 36 tests, and the isolated 10-scenario submission evaluation passes 10 out of 10. Gemini live verification depends on the configured API key, model availability, network, and quota. Sahulat’s next step is production-grade identity and deployment hardening.”

## Gemini-unavailable fallback

Use the manual service/provider/booking path, the Help & Support FAQ search, and the pre-generated evaluation report and sanitized trace sample. State clearly that the live AI dependency is unavailable; never claim a Gemini response was generated during the fallback.
