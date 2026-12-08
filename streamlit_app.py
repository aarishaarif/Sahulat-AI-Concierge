"""Website-like Streamlit experience for Sahulat AI Concierge."""

from __future__ import annotations

import os
import time
import uuid
from pathlib import Path

import pandas as pd
import streamlit as st

from app.config import DATA_DIR, PROJECT_ROOT
from app.guardrails import confirm_pending_action, prepare_booking_action, prepare_cancellation_action, prepare_payment_action
from app.llm_graph import LLMOrchestratorAgent
from app.tools import (cancel_booking, check_availability, create_booking, register_customer,
                       retrieve_booking_history, retrieve_policy, retrieve_simulated_payments,
                       search_providers, simulate_wallet_charge, validate_customer_id)
from app.tracing import read_trace_events

DB_PATH = PROJECT_ROOT / ".sahulat_tools.sqlite3"
MAX_CHAT_MESSAGES = 12
NAV_ITEMS = [("Home", "Home"), ("Services", "Services"), ("AI Concierge", "AI Concierge"), ("My Bookings", "My Bookings"), ("Help & Support", "Help & Support")]


def _init_state() -> None:
    defaults = {"session_id": f"streamlit-{uuid.uuid4().hex[:10]}", "page": "Welcome", "page_history": [],
                "customer_id": "", "messages": [], "booking_selection": None, "pending_booking": None,
                "pending_cancel": None, "pending_payment": None, "llm_agent": None, "llm_error": None,
                "last_request_key": None, "last_request_at": 0.0,
                "selected_category": "Home Services", "selected_service_id": None, "selected_area": None}
    for key, value in defaults.items():
        if key not in st.session_state: st.session_state[key] = value


def _route(page: str, *, remember: bool = True, **values) -> None:
    current = st.session_state.get("page", "Welcome")
    if remember and current != page and current not in {"Welcome", "Home"}:
        history = st.session_state.page_history
        if not history or history[-1] != current: history.append(current)
        st.session_state.page_history = history[-8:]
    for key, value in values.items(): st.session_state[key] = value
    st.session_state.page = page
    st.rerun()


def _back(fallback: str = "Home") -> None:
    history = st.session_state.page_history
    if history:
        st.session_state.page_history = history[:-1]
        st.session_state.page = history[-1]
        st.rerun()
    _route(fallback, remember=False)


def _logout() -> None:
    for key, value in {"customer_id": "", "messages": [], "booking_selection": None, "pending_booking": None,
                       "pending_cancel": None, "pending_payment": None, "page_history": [], "llm_agent": None,
                       "llm_error": None, "last_request_key": None, "last_request_at": 0.0,
                       "page": "Welcome", "session_id": f"streamlit-{uuid.uuid4().hex[:10]}"}.items(): st.session_state[key] = value


def _new_chat() -> None:
    """Start a fresh conversation without logging the customer out."""

    st.session_state.messages = []
    st.session_state.pop("next_prompt", None)
    st.session_state.session_id = f"streamlit-{uuid.uuid4().hex[:10]}"
    st.session_state.llm_error = None


def _styles() -> None:
    st.markdown("""
    <style>
    :root { --mint:#E6F5EF; --sage:#B8E0D2; --emerald:#287D68; --paper:#F7FAF8; --ink:#203B35; --muted:#64748B; --line:#D5E5DE; --white:#FFFFFF; }
    .stApp { background:var(--paper); color:var(--ink); }
    .block-container { max-width:1180px; padding:1rem clamp(1rem,4vw,3rem) 4rem; }
    [data-testid="stSidebar"], [data-testid="stHeader"] { display:none; }
    .sahulat-nav { border-bottom:1px solid var(--line); padding:.2rem 0 1rem; margin-bottom:1.5rem; }
    .brand { color:var(--ink); font-size:1.18rem; font-weight:800; padding:.45rem 0; white-space:nowrap; }
    .brand span { color:var(--emerald); }
    .hero { background:var(--mint); border:1px solid var(--sage); border-radius:24px; padding:clamp(1.4rem,4vw,2.4rem); box-shadow:0 12px 32px rgba(32,59,53,.06); }
    .hero h1 { font-size:clamp(2rem,5vw,3.35rem); line-height:1.05; color:var(--ink); margin:.35rem 0 .8rem; letter-spacing:-.045em; }
    .hero p { color:#426158; font-size:1.04rem; max-width:700px; }
    .eyebrow { color:var(--emerald); font-size:.75rem; font-weight:800; text-transform:uppercase; letter-spacing:.14em; }
    .card { border:1px solid var(--line); border-radius:18px; background:var(--white); padding:1.15rem; min-height:128px; box-shadow:0 5px 18px rgba(32,59,53,.045); }
    .card h3 { color:var(--ink); margin:.2rem 0 .4rem; font-size:1.05rem; }
    .card p { color:var(--muted); margin:0; font-size:.92rem; line-height:1.5; }
    .section-title { color:var(--ink); margin-top:1.6rem; }
    .crumb { color:var(--muted); font-size:.9rem; margin:.3rem 0 1rem; }
    .step-label { color:var(--emerald); font-weight:700; font-size:.9rem; }
    div[data-testid="stForm"] { border:1px solid var(--line); border-radius:18px; padding:1.25rem; background:var(--white); }
    div.stButton > button { border-radius:11px; min-height:2.55rem; border:1px solid var(--line); color:var(--ink); background:var(--white); transition:all .18s ease; }
    div.stButton > button:hover { border-color:var(--emerald); color:var(--emerald); transform:translateY(-1px); }
    div.stButton > button[kind="primary"] { background:var(--emerald); border-color:var(--emerald); color:white; }
    h1, h2, h3 { color:var(--ink); }
    [data-testid="stChatInput"], [data-testid="stChatInput"] form { width:100%; opacity:1; visibility:visible; }
    @media (max-width:760px) { .block-container { padding:.6rem .8rem 3rem; } .sahulat-nav { overflow-x:auto; } .brand { font-size:1rem; } }
    </style>
    """, unsafe_allow_html=True)


def _nav() -> None:
    st.markdown('<div class="sahulat-nav">', unsafe_allow_html=True)
    columns = st.columns([1.8, 1, 1, 1.25, 1.15, 1.3, .8], gap="small")
    with columns[0]: st.markdown('<div class="brand">Sahulat <span>AI Concierge</span></div>', unsafe_allow_html=True)
    for column, (label, page) in zip(columns[1:6], NAV_ITEMS):
        with column:
            active = st.session_state.page == page
            if st.button(f"✓ {label}" if active else label, key=f"nav_{page}", use_container_width=True, type="primary" if active else "secondary"):
                _route(page, remember=False)
    with columns[6]:
        if st.button("Logout", key="nav_logout", use_container_width=True): _logout(); st.rerun()
    st.markdown('</div>', unsafe_allow_html=True)


def _backbar(label: str = "Back") -> None:
    left, right = st.columns([1, 5])
    with left:
        if st.button(f"← {label}", key=f"back_{st.session_state.page}"): _back()
    with right: st.markdown(f'<div class="crumb">Home <span>›</span> {st.session_state.page}</div>', unsafe_allow_html=True)


def _welcome() -> None:
    st.markdown('<div class="hero"><div class="eyebrow">Sahulat · everyday help, made simple</div><h1>Your trusted local service concierge.</h1><p>Find verified home services, discover health appointments, manage bookings, and get policy answers grounded in Sahulat’s help centre.</p></div>', unsafe_allow_html=True)
    st.markdown('<h2 class="section-title">Get started</h2>', unsafe_allow_html=True)
    mode = st.radio("Access option", ["Existing customer", "Create account"], horizontal=True, label_visibility="collapsed")
    if mode == "Existing customer":
        with st.form("existing_customer_form"):
            st.subheader("Welcome back")
            customer_id = st.text_input("Customer ID", placeholder="Example: C00001 or CAPP000001", help="Demo access mechanism; not production authentication.")
            submitted = st.form_submit_button("Continue", type="primary", use_container_width=True)
        if submitted:
            result = validate_customer_id(customer_id, DB_PATH)
            if result["success"]: st.session_state.customer_id = result["data"]["customer_id"]; st.session_state.page = "Home"; st.rerun()
            else: st.error(result["message"])
        st.caption("Customer ID access is a simplified hackathon demonstration mechanism, not production authentication.")
    else:
        areas = sorted({area.strip() for value in pd.read_csv(DATA_DIR / "providers.csv")["areas_served"] for area in str(value).split(";") if area.strip()})
        with st.form("new_customer_form"):
            st.subheader("Create your Sahulat account")
            full_name = st.text_input("Full name *", help="Required")
            first, second = st.columns(2)
            with first: email = st.text_input("Email (optional)", help="Provide email, phone, or both.")
            with second: phone = st.text_input("Phone (optional)", help="Use 03XXXXXXXXX or +923XXXXXXXXX.")
            first, second = st.columns(2)
            with first: area = st.selectbox("Area", areas)
            with second: language = st.selectbox("Preferred language", ["English", "Roman Urdu"])
            submitted = st.form_submit_button("Create account", type="primary", use_container_width=True)
        if submitted:
            with st.spinner("Creating your Sahulat account..."):
                result = register_customer(full_name, area, email=email, phone=phone, preferred_language=language, db_path=DB_PATH)
            if result["success"]:
                st.session_state.customer_id = result["data"]["customer_id"]; st.session_state.page = "Home"
                st.success(f"Account created. Your Customer ID is {result['data']['customer_id']}."); st.code(result["data"]["customer_id"], language=None)
                st.info("Save this ID for the demo. Customer ID access is not production authentication.")
                if st.button("Continue to Sahulat"): st.rerun()
            else: st.error(result["message"])


def _home() -> None:
    st.markdown('<div class="hero"><div class="eyebrow">Your Sahulat workspace</div><h1>Welcome back.</h1><p>Ask the concierge, explore real provider availability, or manage your bookings from one calm workspace.</p></div>', unsafe_allow_html=True)
    st.markdown('<h2 class="section-title">What can we help with?</h2>', unsafe_allow_html=True)
    cards = [("Home Services", "Find electricians, plumbers, cleaning, and more.", "Home Services"), ("Health Appointments", "Discover real health providers and available slots.", "Health"), ("My Bookings", "Review and manage your booking history.", None), ("Policies & Support", "Get FAQ-grounded refund and payment answers.", None)]
    columns = st.columns(4)
    for index, (title, description, category) in enumerate(cards):
        with columns[index]:
            st.markdown(f'<div class="card"><h3>{title}</h3><p>{description}</p></div>', unsafe_allow_html=True)
            if st.button("Explore", key=f"home_card_{index}", use_container_width=True):
                if category: _route("Services", selected_category=category, selected_service_id=None, selected_area=None)
                else: _route("My Bookings" if title == "My Bookings" else "Help & Support")
    st.markdown('<h2 class="section-title">Suggested action</h2>', unsafe_allow_html=True)
    if st.button("Ask AI Concierge", type="primary", use_container_width=True): _route("AI Concierge")


@st.cache_data(show_spinner=False)
def _service_data():
    return (pd.read_csv(DATA_DIR / "services.csv"), pd.read_csv(DATA_DIR / "providers.csv"), pd.read_csv(DATA_DIR / "provider_availability.csv"))


def _service_label(row) -> str: return f"{row.service_name} · PKR {row.min_price_pkr:,}–{row.max_price_pkr:,}"


def _services() -> None:
    _backbar("Home"); st.title("Find a service"); st.caption("Verified providers, real price ranges, and available slots from the Sahulat data pack.")
    services, providers, _ = _service_data(); categories = ["Home Services", "Health"]
    category_index = categories.index(st.session_state.selected_category) if st.session_state.selected_category in categories else 0
    category_key = f"service_category_widget_{st.session_state.selected_category}"
    if category_key not in st.session_state: st.session_state[category_key] = categories[category_index]
    category = st.radio("Service category", categories, horizontal=True, key=category_key)
    if category != st.session_state.selected_category: st.session_state.selected_category = category; st.session_state.selected_service_id = None; st.session_state.booking_selection = None
    service_rows = services[services.category == category].reset_index(drop=True); service_ids = service_rows.service_id.tolist()
    current_id = st.session_state.selected_service_id if st.session_state.selected_service_id in service_ids else service_ids[0]
    service_key = f"specific_service_widget_{category}"
    if st.session_state.get(service_key) not in service_ids: st.session_state[service_key] = current_id
    service_id = st.selectbox("Specific service", service_ids, format_func=lambda value: _service_label(service_rows[service_rows.service_id == value].iloc[0]), key=service_key)
    st.session_state.selected_service_id = service_id
    areas = sorted({area.strip() for value in providers.areas_served for area in str(value).split(";") if area.strip()}); default_area = st.session_state.selected_area if st.session_state.selected_area in areas else areas[0]
    area_key = f"service_area_widget_{category}"
    if st.session_state.get(area_key) not in areas: st.session_state[area_key] = default_area
    area = st.selectbox("Area", areas, key=area_key); st.session_state.selected_area = area
    service = services[services.service_id == service_id].iloc[0]; result = search_providers(service_id, area)
    options = result.get("data", {}).get("providers", []) if result.get("success") else []
    if not options: st.info("No matching providers were found. Try another area or service."); return
    st.markdown(f'<h2 class="section-title">{len(options)} provider options</h2>', unsafe_allow_html=True); columns = st.columns(3)
    for index, provider in enumerate(options):
        with columns[index % 3]:
            st.markdown(f'<div class="card"><h3>{provider["provider_name"]}</h3><p>{service.service_name} · {area}<br>★ {provider["rating_avg"]:.2f} · {provider["years_experience"]} years · {"Verified" if provider["verified"] else "Unverified"}<br>PKR {service.min_price_pkr:,}–{service.max_price_pkr:,}</p></div>', unsafe_allow_html=True)
            c1, c2 = st.columns(2)
            with c1:
                if st.button("View details", key=f"details_{provider['provider_id']}", use_container_width=True): _route("Provider Details", selected_service_id=service_id, selected_area=area, booking_selection={"service_id": service_id, "provider_id": provider["provider_id"], "area": area})
            with c2:
                if st.button("Book now", key=f"provider_{provider['provider_id']}", type="primary", use_container_width=True): _route("Booking", selected_service_id=service_id, selected_area=area, booking_selection={"service_id": service_id, "provider_id": provider["provider_id"], "area": area})


def _provider_details() -> None:
    _backbar("Results"); services, providers, _ = _service_data(); selection = st.session_state.booking_selection
    if not selection: _route("Services", remember=False)
    service = services[services.service_id == selection["service_id"]].iloc[0]; provider = providers[providers.provider_id == selection["provider_id"]].iloc[0]
    st.markdown(f'<div class="hero"><div class="eyebrow">Provider profile</div><h1>{provider.provider_name}</h1><p>{service.service_name} · ★ {provider.rating_avg:.2f} · {provider.years_experience} years experience · {"Verified provider" if provider.verified else "Provider"}</p></div>', unsafe_allow_html=True)
    st.markdown(f'<div class="card"><h3>Service information</h3><p>Serving {selection["area"]} and nearby areas.<br>Typical price: PKR {service.min_price_pkr:,}–{service.max_price_pkr:,}. Choose an available appointment to continue.</p></div>', unsafe_allow_html=True)
    if st.button("Book this provider", type="primary", use_container_width=True): _route("Booking")


def _booking() -> None:
    _backbar("Provider"); services, providers, availability = _service_data(); selection = st.session_state.booking_selection
    if not selection: _route("Services", remember=False)
    service = services[services.service_id == selection["service_id"]].iloc[0]; provider = providers[providers.provider_id == selection["provider_id"]].iloc[0]
    st.markdown('<div class="step-label">Step 3 of 4 · Review and confirm</div>', unsafe_allow_html=True); st.title("Book your appointment"); st.progress(.75, text="Your details are carried forward automatically")
    st.markdown(f'<div class="card"><h3>{service.service_name} with {provider.provider_name}</h3><p>{selection["area"]} · PKR {service.min_price_pkr:,}–{service.max_price_pkr:,}</p></div>', unsafe_allow_html=True)
    dates = sorted(availability[availability.provider_id == provider.provider_id].date.unique().tolist()); selected_date = st.selectbox("Available date", dates, key="booking_date")
    availability_result = check_availability(provider.provider_id, selected_date); slots = availability_result.get("data", {}).get("slots", []) if availability_result.get("success") else []
    if not slots: st.warning("No slots are available on that date."); return
    slot = st.selectbox("Available time", slots, key="booking_slot"); quote = st.number_input("Confirmed quote (PKR)", min_value=int(service.min_price_pkr), max_value=int(service.max_price_pkr), value=int(service.min_price_pkr), step=100, key="booking_quote")
    st.info(f"Review: {service.service_name} · {provider.provider_name} · {selection['area']} · {selected_date} at {slot} · PKR {quote:,}")
    if st.button("Prepare booking confirmation", type="primary", use_container_width=True):
        prepared = prepare_booking_action(st.session_state.session_id, st.session_state.customer_id, provider.provider_id, service.service_id, selected_date, slot, selection["area"], int(quote), DB_PATH)
        if prepared["success"]: st.session_state.pending_booking = {"action_id": prepared["data"]["action_id"], "summary": prepared["data"]["summary"], "payload": {"customer_id": st.session_state.customer_id, "provider_id": provider.provider_id, "service_id": service.service_id, "date": selected_date, "slot": slot, "area": selection["area"], "quoted_price_pkr": int(quote)}}
        else: st.error(prepared["message"])
    pending = st.session_state.pending_booking
    if pending:
        st.warning(pending["summary"])
        if st.button("Confirm and create booking", type="primary", use_container_width=True):
            confirmed = confirm_pending_action(st.session_state.session_id, pending["action_id"], "confirm", DB_PATH)
            if confirmed["success"]:
                created = create_booking(**pending["payload"], confirmed=True, db_path=DB_PATH, session_id=st.session_state.session_id, confirmation_id=pending["action_id"])
                if created["success"]: st.session_state.pending_booking = None; st.session_state.booking_reference = created["data"]["booking_id"]; _route("Confirmation", remember=False)
                else: st.error(created["message"])
            else: st.error(confirmed["message"])


def _confirmation() -> None:
    st.markdown('<div class="hero"><div class="eyebrow">Sahulat booking confirmed</div><h1>You’re all set.</h1><p>Your appointment is secured. Keep this reference for your records.</p></div>', unsafe_allow_html=True)
    st.code(st.session_state.get("booking_reference", "Booking reference unavailable"), language=None)
    if st.button("View my bookings", type="primary"): _route("My Bookings", remember=False)
    if st.button("Return home"): _route("Home", remember=False)


def _llm_agent() -> LLMOrchestratorAgent | None:
    if st.session_state.llm_agent is not None:
        return st.session_state.llm_agent

    try:
        st.session_state.llm_agent = LLMOrchestratorAgent()
        st.session_state.llm_error = None
        return st.session_state.llm_agent

    except Exception as exc:
        st.session_state.llm_error = "The AI service is not configured. Add a Groq or Gemini API key to continue."
        return None

def _conversation_history() -> list[dict[str, str]]:
    """Return bounded plain-text chat context, including specialist handoffs."""

    history: list[dict[str, str]] = []
    for message in st.session_state.messages[-MAX_CHAT_MESSAGES:]:
        content = str(message.get("content", "")).strip()
        result = message.get("result", {})
        if message.get("role") == "assistant" and result.get("handoff"):
            content = f"{content}\n(Handled by {result['handoff']}.)"
        if content:
            history.append({"role": message.get("role", "user"), "content": content})
    return history


def _ai_concierge() -> None:
    _backbar("Home"); st.title("AI Concierge"); st.caption("Gemini classifies your request and LangGraph routes it to a restricted specialist. Sensitive actions still require deterministic confirmation.")
    toolbar_left, toolbar_right = st.columns([4, 1])
    with toolbar_right:
        if st.button("New Chat", key="new_chat", use_container_width=True):
            _new_chat()
    agent = _llm_agent()
    suggestions = ["Find an electrician near me", "Mujhe Clifton mein plumber chahiye", "What is the refund policy?"]
    columns = st.columns(3)
    for column, suggestion in zip(columns, suggestions):
        with column:
            if st.button(suggestion, key=f"suggest_{suggestion}", use_container_width=True): st.session_state.next_prompt = suggestion; st.rerun()
    for message in st.session_state.messages[-MAX_CHAT_MESSAGES:]:
        with st.chat_message(message["role"]):
            st.write(message["content"])
            if message.get("result", {}).get("handoff"): st.caption(f"Handled by {message['result']['handoff']}")
    typed_prompt = st.chat_input("Ask Sahulat anything...")
    prompt = st.session_state.pop("next_prompt", None) or typed_prompt
    if prompt:
        request_key = prompt.strip().casefold()
        now = time.monotonic()
        if request_key == st.session_state.last_request_key and now - st.session_state.last_request_at < 10:
            st.info("That request is already being processed. Please wait for its response.")
            return
        st.session_state.last_request_key = request_key
        st.session_state.last_request_at = now
        st.session_state.messages.append({"role": "user", "content": prompt})
        with st.chat_message("assistant"):
            if agent is None:
                result = {"status": "llm_error", "message": st.session_state.llm_error or "Gemini is not configured."}
                st.error(result["message"])
            else:
                previous_messages = _conversation_history()[:-1]
                with st.status("Gemini is working with the appropriate specialist...", expanded=False) as progress:
                    result = agent.handle(prompt, session_id=st.session_state.session_id, db_path=str(DB_PATH), active_customer_id=st.session_state.customer_id, conversation_history=previous_messages,
                                          previous_specialist=(st.session_state.messages[-2].get("result", {}).get("handoff") if len(st.session_state.messages) >= 2 else None),
                                          progress_callback=lambda text: progress.update(label=text))
                st.write(result.get("message", ""))
                if result.get("handoff"): st.caption(f"Handled by {result['handoff']}")
                if result.get("status") == "llm_error": st.error(result["message"])
        st.session_state.messages.append({"role": "assistant", "content": result.get("message", ""), "result": result})
    if agent is None:
        st.error(st.session_state.llm_error)
        st.code("cp .env.example .env\n# add GROQ_API_KEY (or GOOGLE_API_KEY)\nstreamlit run streamlit_app.py", language="bash")
    with st.expander("Agent Activity", expanded=False):
        st.caption("Sanitized execution events only; hidden model reasoning and personal data are excluded.")
        recent_events = read_trace_events(80)
        st.json(recent_events)
        latest_session_ref = recent_events[-1].get("session_ref") if recent_events else None
        metrics = [event["details"] for event in recent_events
                   if event.get("event") == "llm_request_metrics"
                   and event.get("session_ref") == latest_session_ref]
        if metrics:
            st.caption("Latest request metrics")
            st.json(metrics[-1])


def _bookings() -> None:
    _backbar("Home"); st.title("My Bookings"); history = retrieve_booking_history(st.session_state.customer_id, db_path=DB_PATH)
    if not history["success"]: st.error(history["message"]); return
    bookings = history["data"]["app_bookings"]; payments_result = retrieve_simulated_payments(st.session_state.customer_id, db_path=DB_PATH); paid_booking_ids = {item["booking_id"] for item in payments_result.get("data", {}).get("payments", [])}
    if not bookings: st.info("You do not have app-created bookings yet."); return
    for booking in bookings:
        with st.container(border=True):
            st.subheader(f"{booking['booking_id']} · {booking['status']}"); st.write(f"Service {booking['service_id']} with provider {booking['provider_id']} · {booking['scheduled_date']} at {booking['slot']} · PKR {booking['quoted_price_pkr']}")
            if booking["booking_id"] in paid_booking_ids: st.caption("Payment status: simulated payment recorded")
            elif booking["origin"] == "app_created":
                st.caption("Payment status: not simulated")
                if st.button("Prepare simulated payment", key=f"pay_{booking['booking_id']}"):
                    prepared = prepare_payment_action(st.session_state.session_id, booking["booking_id"], st.session_state.customer_id, int(booking["quoted_price_pkr"]), db_path=DB_PATH)
                    if prepared["success"]: st.session_state.pending_payment = {"action_id": prepared["data"]["action_id"], "booking_id": booking["booking_id"], "amount_pkr": int(booking["quoted_price_pkr"]), "summary": prepared["data"]["summary"]}
                    else: st.error(prepared["message"])
                pending_payment = st.session_state.get("pending_payment")
                if pending_payment and pending_payment["booking_id"] == booking["booking_id"]:
                    st.warning(pending_payment["summary"])
                    if st.button("Confirm simulated payment", key=f"confirm_pay_{booking['booking_id']}"):
                        confirmed = confirm_pending_action(st.session_state.session_id, pending_payment["action_id"], "confirm", DB_PATH)
                        if confirmed["success"]:
                            paid = simulate_wallet_charge(booking["booking_id"], st.session_state.customer_id, pending_payment["amount_pkr"], True, st.session_state.session_id, db_path=DB_PATH, confirmation_id=pending_payment["action_id"])
                            if paid["success"]: st.session_state.pending_payment = None; st.success("Simulated payment recorded. No real money was moved.")
                            else: st.error(paid["message"])
                        else: st.error(confirmed["message"])
            if booking["status"] in {"Pending", "In Progress"}:
                if st.button("Prepare cancellation", key=f"cancel_{booking['booking_id']}"):
                    prepared = prepare_cancellation_action(st.session_state.session_id, booking["booking_id"], st.session_state.customer_id, DB_PATH)
                    if prepared["success"]: st.session_state.pending_cancel = {"action_id": prepared["data"]["action_id"], "booking_id": booking["booking_id"], "summary": prepared["data"]["summary"]}
                pending = st.session_state.get("pending_cancel")
                if pending and pending["booking_id"] == booking["booking_id"]:
                    st.warning(pending["summary"])
                    if st.button("Confirm cancellation", key=f"confirm_cancel_{booking['booking_id']}"):
                        confirmed = confirm_pending_action(st.session_state.session_id, pending["action_id"], "confirm", DB_PATH)
                        if confirmed["success"]:
                            result = cancel_booking(booking["booking_id"], st.session_state.customer_id, True, DB_PATH, st.session_state.session_id, pending["action_id"]); st.success(result["message"] if result["success"] else result["message"])


def _help() -> None:
    _backbar("Home"); st.title("Help & Support"); st.caption("Answers come from the supplied Sahulat policy FAQ."); query = st.text_input("Search the Help Centre", placeholder="refunds, cancellation, payment, safety...")
    if query:
        result = retrieve_policy(query); st.info(result["data"]["answer"] if result.get("success") else result["message"])
    else: st.markdown('<div class="card"><h3>Need a clear answer?</h3><p>Search refunds, cancellation, pricing, accepted payment methods, safety, or support hours.</p></div>', unsafe_allow_html=True)
    if st.button("Ask AI Concierge about this"): _route("AI Concierge")


def main() -> None:
    st.set_page_config(page_title="Sahulat AI Concierge", page_icon="✦", layout="wide", initial_sidebar_state="collapsed"); _init_state(); _styles()
    if not st.session_state.customer_id: _welcome(); return
    _nav(); page = st.session_state.page
    pages = {"Home": _home, "Services": _services, "Provider Details": _provider_details, "Booking": _booking, "Confirmation": _confirmation, "AI Concierge": _ai_concierge, "My Bookings": _bookings, "Help & Support": _help}
    pages.get(page, _home)()


if __name__ == "__main__": main()
