"""Website-like Streamlit experience for Sahulat AI Concierge."""

from __future__ import annotations

import os
import time
import uuid
from pathlib import Path

import pandas as pd
import streamlit as st

from app.config import DATA_DIR, PROJECT_ROOT
from app.auth import AuthConfigurationError, AuthError, SupabaseAuth
from app.authz import (complete_pending_registration, customer_for_user,
                       link_existing_customer_by_verified_email,
                       pending_registration_for_user,
                       role_for_user, save_pending_registration)
from app.admin import (AuthorizationError, STATUS_CANCELLED, STATUS_CONFIRMED,
                       STATUS_COMPLETED, STATUS_REJECTED, booking_rows,
                       booking_audit_rows, count_bookings, customer_rows,
                       dashboard_stats, mutate_booking_status, payment_rows, record_admin_access,
                       require_admin)
from app.database import DatabaseConfigurationError, DatabaseConnectionError, load_database_config, open_database
from app.guardrails import confirm_pending_action, prepare_booking_action, prepare_cancellation_action, prepare_payment_action
from app.llm_graph import LLMOrchestratorAgent
from app.tools import (cancel_booking, check_availability, create_booking, register_customer,
                       retrieve_booking_history, retrieve_policy, retrieve_simulated_payments,
                       search_providers, simulate_wallet_charge)
from app.tracing import read_trace_events

try:
    _DATABASE_CONFIG = load_database_config()
    DATABASE_CONFIGURATION_ERROR = None
    DB_PATH = _DATABASE_CONFIG.database_url if _DATABASE_CONFIG.backend == "postgres" else _DATABASE_CONFIG.sqlite_path
except DatabaseConfigurationError as exc:
    _DATABASE_CONFIG = None
    DATABASE_CONFIGURATION_ERROR = str(exc)
    DB_PATH = None
MAX_CHAT_MESSAGES = 12
NAV_ITEMS = [("Home", "Home"), ("Services", "Services"), ("AI Concierge", "AI Concierge"), ("My Bookings", "My Bookings"), ("Help & Support", "Help & Support")]


def _init_state() -> None:
    defaults = {"session_id": f"streamlit-{uuid.uuid4().hex[:10]}", "page": "Welcome", "page_history": [],
                "customer_id": "", "auth_user_id": None, "auth_email": "", "auth_email_confirmed": False, "auth_last_refreshed_at": 0.0, "role": None,
                "pending_profile": None, "auth_intent": None, "messages": [], "booking_selection": None, "pending_booking": None,
                "pending_cancel": None, "pending_payment": None, "llm_agent": None, "llm_error": None,
                "last_request_key": None, "last_request_at": 0.0,
                "selected_category": "Home Services", "selected_service_id": None, "selected_area": None,
                "admin_page": "Overview", "admin_login": False}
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
    session_id = st.session_state.get("session_id", "")
    if DB_PATH:
        try:
            connection = open_database(DB_PATH)
            connection.execute("UPDATE pending_actions SET status = 'expired' WHERE session_id = ? AND status IN ('pending', 'confirmed')", (session_id,))
            connection.execute("DELETE FROM session_context WHERE session_id = ?", (session_id,))
            connection.execute("DELETE FROM session_spend WHERE session_id = ?", (session_id,))
            connection.commit()
            connection.close()
        except Exception:
            pass
    try:
        if st.session_state.get("auth_user_id"):
            SupabaseAuth().sign_out()
    except (AuthConfigurationError, AuthError):
        pass
    for key, value in {"customer_id": "", "messages": [], "booking_selection": None, "pending_booking": None,
                       "pending_cancel": None, "pending_payment": None, "page_history": [], "llm_agent": None,
                       "llm_error": None, "last_request_key": None, "last_request_at": 0.0,
                       "auth_user_id": None, "auth_email": "", "auth_email_confirmed": False, "auth_last_refreshed_at": 0.0, "role": None,
                       "pending_profile": None, "auth_intent": None, "admin_login": False, "admin_page": "Overview",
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
    :root { --mint:#E6F5EF; --sage:#B8E0D2; --emerald:#287D68; --paper:#F7FAF8; --ink:#203B35; --muted:#64748B; --line:#D5E5DE; --white:#FFFFFF; --amber:#B7791F; --amber-bg:#FFF7E6; --red:#B42318; --red-bg:#FFF0EE; --teal:#167C80; --grey:#667085; --grey-bg:#F2F4F7; }
    .stApp { background:var(--paper); color:var(--ink); }
    .block-container { max-width:1180px; padding:1.4rem clamp(1rem,4vw,3rem) 4.5rem; }
    [data-testid="stSidebar"] { display:none; }
    [data-testid="stHeader"] { background:transparent; }
    .sahulat-nav { border-bottom:1px solid var(--line); padding:.15rem 0 1rem; margin-bottom:1.8rem; }
    .brand { color:var(--ink); font-size:1.2rem; font-weight:800; padding:.5rem 0; white-space:nowrap; letter-spacing:-.02em; }
    .brand span { color:var(--emerald); }
    .hero { background:var(--mint); border:1px solid var(--sage); border-radius:24px; padding:clamp(1.5rem,4vw,2.7rem); box-shadow:0 12px 32px rgba(32,59,53,.06); }
    .hero h1 { font-size:clamp(2rem,5vw,3.35rem); line-height:1.05; color:var(--ink); margin:.35rem 0 .8rem; letter-spacing:-.045em; }
    .hero p { color:#426158; font-size:1.04rem; max-width:700px; line-height:1.6; }
    .eyebrow { color:var(--emerald); font-size:.75rem; font-weight:800; text-transform:uppercase; letter-spacing:.14em; }
    .card { border:1px solid var(--line); border-radius:18px; background:var(--white); padding:1.2rem; min-height:128px; box-shadow:0 5px 18px rgba(32,59,53,.045); }
    .card h3 { color:var(--ink); margin:.2rem 0 .45rem; font-size:1.05rem; }
    .card p { color:var(--muted); margin:0; font-size:.92rem; line-height:1.55; }
    .section-title { color:var(--ink); margin-top:1.8rem; letter-spacing:-.02em; }
    .crumb { color:var(--muted); font-size:.88rem; margin:.45rem 0 1.1rem; }
    .step-label { color:var(--emerald); font-weight:800; font-size:.82rem; text-transform:uppercase; letter-spacing:.08em; }
    .auth-note { color:var(--muted); font-size:.9rem; line-height:1.55; margin:.5rem 0 1rem; }
    .status-badge { display:inline-flex; align-items:center; gap:.35rem; border-radius:999px; padding:.28rem .65rem; font-size:.78rem; font-weight:750; line-height:1; border:1px solid transparent; }
    .status-pending { color:var(--amber); background:var(--amber-bg); border-color:#F3D49B; }
    .status-confirmed { color:var(--emerald); background:var(--mint); border-color:var(--sage); }
    .status-completed { color:var(--teal); background:#E8F7F7; border-color:#B8E4E5; }
    .status-rejected { color:var(--red); background:var(--red-bg); border-color:#F3C1BC; }
    .status-cancelled { color:var(--grey); background:var(--grey-bg); border-color:#D0D5DD; }
    .status-neutral { color:var(--muted); background:#F8FAFC; border-color:var(--line); }
    div[data-testid="stForm"] { border:1px solid var(--line); border-radius:18px; padding:1.35rem; background:var(--white); box-shadow:0 5px 18px rgba(32,59,53,.035); }
    div.stButton > button { border-radius:11px; min-height:2.55rem; border:1px solid var(--line); color:var(--ink); background:var(--white); font-weight:650; transition:border-color .15s ease, color .15s ease, background .15s ease; }
    div.stButton > button:hover { border-color:var(--emerald); color:var(--emerald); }
    div.stButton > button[kind="primary"] { background:var(--emerald); border-color:var(--emerald); color:white; }
    div[data-testid="stMetric"] { background:var(--white); border:1px solid var(--line); border-radius:16px; padding:.85rem 1rem; box-shadow:0 5px 18px rgba(32,59,53,.04); }
    div[data-testid="stMetricLabel"] { color:var(--muted); font-size:.78rem; }
    div[data-testid="stMetricValue"] { color:var(--ink); font-size:1.45rem; }
    div[data-testid="stDataFrame"] { border:1px solid var(--line); border-radius:14px; overflow:hidden; }
    [data-testid="stChatMessage"] { border:1px solid var(--line); border-radius:16px; padding:.55rem .85rem; margin:.55rem 0; background:var(--white); }
    [data-testid="stChatMessage"] p { line-height:1.55; }
    [data-testid="stChatInput"], [data-testid="stChatInput"] form { width:100%; opacity:1; visibility:visible; }
    [data-testid="stExpander"] { border-color:var(--line); border-radius:14px; }
    @media (max-width:760px) {
        .block-container { padding:.75rem .85rem 3.5rem; }
        .sahulat-nav { margin-bottom:1.15rem; }
        .brand { font-size:1.05rem; }
        .hero { border-radius:18px; padding:1.35rem; }
        .hero h1 { font-size:2rem; }
        .card { min-height:0; padding:1rem; }
        div[data-testid="stForm"] { padding:1rem; }
        div[data-testid="stMetric"] { padding:.7rem .8rem; }
        [data-testid="stDataFrame"] { font-size:.78rem; }
    }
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
    if st.session_state.get("role") == "admin":
        if st.button("Admin access", key="nav_admin", type="secondary"):
            _route("Admin Access", remember=False)
    st.markdown('</div>', unsafe_allow_html=True)


def _backbar(label: str = "Back") -> None:
    left, right = st.columns([1, 5])
    with left:
        if st.button(f"← {label}", key=f"back_{st.session_state.page}"): _back()
    with right: st.markdown(f'<div class="crumb">Home <span>›</span> {st.session_state.page}</div>', unsafe_allow_html=True)


def _auth_service() -> SupabaseAuth | None:
    try:
        return SupabaseAuth()
    except (AuthConfigurationError, AuthError) as exc:
        st.error(str(exc))
        return None


def _persist_registration_intent(user_id: str, profile: dict) -> None:
    connection = open_database(DB_PATH)
    try:
        save_pending_registration(connection, user_id, profile)
    finally:
        connection.close()


def _email_is_confirmed(user: object | None) -> bool:
    return bool(getattr(user, "email_confirmed_at", None) or getattr(user, "confirmed_at", None))


def _provision_new_customer_if_pending(user_id: str, email: str) -> bool:
    """Provision a durable new-registration intent exactly once after Auth login."""

    connection = open_database(DB_PATH)
    try:
        pending = pending_registration_for_user(connection, user_id)
        if not pending:
            return False
        existing = connection.execute(
            "SELECT customer_id FROM app_customers WHERE lower(email) = lower(?) "
            "UNION ALL SELECT customer_id FROM reference_customers WHERE lower(email) = lower(?) LIMIT 1",
            (email.strip(), email.strip()),
        ).fetchone()
    finally:
        connection.close()
    if existing:
        st.session_state.auth_intent = "activate_existing"
        return False
    profile = {
        "full_name": pending["full_name"],
        "area": pending["area"],
        "email": pending["email"],
        "phone": pending.get("phone") or "",
        "preferred_language": pending["preferred_language"],
    }
    result = register_customer(**profile, db_path=DB_PATH, auth_user_id=user_id)
    if result["success"]:
        connection = open_database(DB_PATH)
        try:
            complete_pending_registration(connection, user_id)
        finally:
            connection.close()
        st.session_state.customer_id = result["data"]["customer_id"]
        st.session_state.role = "customer"
        st.session_state.auth_intent = None
        st.session_state.pending_profile = None
        st.session_state.page = "Home"
        return True
    # A repeated callback may race with a prior successful provisioning.
    connection = open_database(DB_PATH)
    try:
        profile_row = customer_for_user(connection, user_id)
    finally:
        connection.close()
    if profile_row:
        st.session_state.customer_id = profile_row["customer_id"]
        st.session_state.role = "customer"
        st.session_state.auth_intent = None
        st.session_state.page = "Home"
        return True
    st.error(result["message"])
    return False


def _set_auth_session(result: dict, *, email: str, email_confirmed: bool = False) -> None:
    st.session_state.auth_user_id = result["user_id"]
    st.session_state.auth_email = email.strip().lower()
    st.session_state.auth_email_confirmed = email_confirmed
    session = result.get("session")
    if session is not None:
        st.session_state.auth_access_token = getattr(session, "access_token", "")
        st.session_state.auth_refresh_token = getattr(session, "refresh_token", "")
        st.session_state.auth_last_refreshed_at = time.time()
    connection = open_database(DB_PATH)
    try:
        profile = customer_for_user(connection, result["user_id"])
        role = role_for_user(connection, result["user_id"]) or ("customer" if profile else None)
    finally:
        connection.close()
    if not profile and email_confirmed:
        if _provision_new_customer_if_pending(result["user_id"], email):
            st.rerun()
        connection = open_database(DB_PATH)
        try:
            profile = customer_for_user(connection, result["user_id"])
            role = role_for_user(connection, result["user_id"]) or ("customer" if profile else None)
        finally:
            connection.close()
    if profile:
        st.session_state.customer_id = profile["customer_id"]
        st.session_state.role = role
        st.session_state.page = "Home"
        st.rerun()
    elif role == "admin":
        st.session_state.role = "admin"
        st.session_state.page = "Admin Access"
        st.rerun()


def _refresh_auth_session() -> bool:
    refresh_token = st.session_state.get("auth_refresh_token", "")
    if not st.session_state.get("auth_user_id") or not refresh_token:
        return True
    if time.time() - float(st.session_state.get("auth_last_refreshed_at", 0.0)) < 300:
        return True
    try:
        result = SupabaseAuth().refresh_session(refresh_token)
        session = getattr(result, "session", None) or result
        st.session_state.auth_access_token = getattr(session, "access_token", st.session_state.auth_access_token)
        st.session_state.auth_refresh_token = getattr(session, "refresh_token", refresh_token)
        st.session_state.auth_last_refreshed_at = time.time()
        return True
    except (AuthConfigurationError, AuthError):
        _logout()
        st.error("Your session has expired. Please sign in again.")
        return False
def _complete_profile() -> None:
    st.markdown('<div class="hero"><div class="eyebrow">Finish your Sahulat account</div><h1>Complete your profile.</h1><p>Your verified Auth account is ready. Add your Sahulat details to generate your customer ID automatically.</p></div>', unsafe_allow_html=True)
    if not st.session_state.get("auth_email_confirmed"):
        st.warning("Please verify your email before creating the customer profile.")
        return
    if st.button("← Back to account access", key="profile_back"):
        _logout(); st.rerun()
    pending = None
    connection = open_database(DB_PATH)
    try:
        pending = pending_registration_for_user(connection, st.session_state.auth_user_id)
    finally:
        connection.close()
    areas = sorted({area.strip() for value in pd.read_csv(DATA_DIR / "providers.csv")["areas_served"] for area in str(value).split(";") if area.strip()})
    with st.form("complete_profile_form"):
        full_name = st.text_input("Full name *", value=(pending or {}).get("full_name", ""))
        email = st.text_input("Verified email", value=st.session_state.get("auth_email", ""), disabled=True)
        phone = st.text_input("Phone (optional)", value=(pending or {}).get("phone", ""))
        area = st.selectbox("Area", areas, index=areas.index(pending["area"]) if pending and pending.get("area") in areas else 0)
        languages = ["English", "Roman Urdu"]
        preferred = st.selectbox("Preferred language", languages, index=languages.index(pending["preferred_language"]) if pending and pending.get("preferred_language") in languages else 0)
        submitted = st.form_submit_button("Complete account", type="primary", use_container_width=True)
    if submitted:
        if not full_name.strip():
            st.error("Full name is required.")
            return
        profile = {"full_name": full_name, "area": area, "email": email, "phone": phone, "preferred_language": preferred}
        _persist_registration_intent(st.session_state.auth_user_id, profile)
        result = register_customer(**profile, db_path=DB_PATH, auth_user_id=st.session_state.auth_user_id)
        if result["success"]:
            connection = open_database(DB_PATH)
            try:
                complete_pending_registration(connection, st.session_state.auth_user_id)
            finally:
                connection.close()
            st.session_state.customer_id = result["data"]["customer_id"]
            st.session_state.role = "customer"
            st.session_state.auth_intent = None
            st.session_state.page = "Home"
            st.success("Your Sahulat profile is ready.")
            st.rerun()
        else:
            st.error(result["message"])


def _account_recovery() -> None:
    st.markdown('<div class="hero"><div class="eyebrow">Account setup</div><h1>Choose how to continue.</h1><p>Your authenticated session is secure. Complete a new profile or activate a matching existing Sahulat record.</p></div>', unsafe_allow_html=True)
    left, right = st.columns(2)
    with left:
        if st.button("← Back", key="recovery_back", use_container_width=True):
            _logout(); st.rerun()
    with right:
        if st.button("Logout", key="recovery_logout", use_container_width=True):
            _logout(); st.rerun()
    recovery_options = ["Complete new profile", "Activate existing record"]
    recovery_index = 1 if st.session_state.get("auth_intent") == "activate_existing" else 0
    option = st.radio("Account setup option", recovery_options, index=recovery_index, horizontal=True)
    if option == "Complete new profile":
        _complete_profile()
    else:
        _activate_existing_account()


def _activate_existing_account() -> None:
    st.markdown('<div class="hero"><div class="eyebrow">Secure account activation</div><h1>Connect your existing Sahulat record.</h1><p>Your verified email must match the existing record. A customer ID alone is never sufficient.</p></div>', unsafe_allow_html=True)
    if not st.session_state.get("auth_email_confirmed"):
        st.warning("Verify your email address, then sign in again before linking an existing record.")
        return
    with st.form("activate_existing_account_form"):
        customer_id = st.text_input("Existing customer ID")
        submitted = st.form_submit_button("Verify and connect", type="primary", use_container_width=True)
    if submitted:
        connection = open_database(DB_PATH)
        try:
            link_existing_customer_by_verified_email(connection, st.session_state.auth_user_id, customer_id, st.session_state.auth_email, True)
            profile = customer_for_user(connection, st.session_state.auth_user_id)
            linked_role = role_for_user(connection, st.session_state.auth_user_id) or "customer"
        except Exception as exc:
            st.error(str(exc))
            return
        finally:
            connection.close()
        if profile:
            st.session_state.customer_id = profile["customer_id"]
            st.session_state.role = linked_role
            st.session_state.page = "Home"
            st.rerun()


def _admin_access() -> None:
    """Render the isolated admin workspace after a fresh backend role check."""
    if not st.session_state.get("auth_user_id") or not DB_PATH:
        st.error("Administrator authentication is required."); return
    connection = open_database(DB_PATH)
    try:
        require_admin(connection, st.session_state.auth_user_id)
    except AuthorizationError as exc:
        record_admin_access(st.session_state.get("auth_user_id"), "dashboard_access", "denied")
        st.error(str(exc)); return
    finally:
        connection.close()
    record_admin_access(st.session_state.auth_user_id, "dashboard_access")
    _admin_layout()


def _masked(value: object, keep: int = 2) -> str:
    text = str(value or "")
    if not text: return "—"
    return text[:keep] + "••••" if len(text) > keep else "••••"


def _status_badge(status: str) -> str:
    label = str(status or "Unknown").strip() or "Unknown"
    slug = {"Pending": "pending", "Confirmed": "confirmed", "Completed": "completed", "Rejected": "rejected", "Cancelled": "cancelled"}.get(label, "neutral")
    return f'<span class="status-badge status-{slug}">{label}</span>'


def _admin_connection():
    connection = open_database(DB_PATH)
    try:
        require_admin(connection, st.session_state.get("auth_user_id"))
    except Exception:
        connection.close(); raise
    return connection


def _admin_layout() -> None:
    st.markdown("<style>[data-testid='stSidebar']{display:block!important;background:#F0F8F4;border-right:1px solid #D5E5DE}[data-testid='stSidebar'] .stRadio label{color:#203B35;font-weight:600}[data-testid='stSidebar'] .stButton button{width:100%}</style>", unsafe_allow_html=True)
    st.markdown('<div class="admin-shell">', unsafe_allow_html=True)
    with st.sidebar:
        st.markdown("### Sahulat <span style='color:#287D68'>Admin</span>", unsafe_allow_html=True)
        st.caption(st.session_state.get("auth_email", "Verified administrator"))
        options = ["Overview", "Bookings", "Customers", "Providers", "Payments", "Agent Activity", "Audit Logs", "Settings"]
        st.session_state.admin_page = st.radio("Administration", options, index=options.index(st.session_state.get("admin_page", "Overview")), label_visibility="collapsed")
        st.divider()
        st.caption("Secure operations workspace")
        if st.button("Log out", use_container_width=True, type="primary"):
            _logout(); st.rerun()
    page = st.session_state.admin_page
    pages = {"Overview": _admin_overview, "Bookings": _admin_bookings, "Customers": _admin_customers,
             "Providers": _admin_providers, "Payments": _admin_payments, "Agent Activity": _admin_activity,
             "Audit Logs": _admin_audit, "Settings": _admin_settings}
    pages[page]()
    st.markdown('</div>', unsafe_allow_html=True)


def _admin_overview() -> None:
    st.title("Operations overview")
    st.caption("Live records from the configured Supabase PostgreSQL database. No statistics are fabricated.")
    connection = _admin_connection()
    try:
        stats = dashboard_stats(connection, st.session_state.auth_user_id)
        bookings = booking_rows(connection, st.session_state.auth_user_id, limit=1000)
    finally: connection.close()
    providers = pd.read_csv(DATA_DIR / "providers.csv")
    stats["total_providers"] = len(providers)
    cards = [("Customers", stats["total_customers"]), ("Providers", stats["total_providers"]), ("Bookings", stats["total_bookings"]), ("Pending", stats["pending_bookings"]), ("Confirmed", stats["confirmed_bookings"]), ("Rejected", stats["rejected_bookings"]), ("Completed", stats["completed_bookings"]), ("Cancelled", stats["cancelled_bookings"]), ("Simulated payments", f"PKR {stats['simulated_payment_total_pkr']:,}")]
    columns = st.columns(4)
    for index, (label, value) in enumerate(cards):
        with columns[index % 4]: st.metric(label, value)
    frame = pd.DataFrame(bookings)
    left, right = st.columns(2)
    if frame.empty:
        st.info("No booking records are available yet.")
    else:
        with left:
            st.subheader("Booking trend")
            dated = frame.assign(scheduled_date=pd.to_datetime(frame.scheduled_date, errors="coerce")).dropna(subset=["scheduled_date"])
            trend = dated.assign(month=dated.scheduled_date.dt.to_period("M").astype(str)).groupby("month").size().rename("bookings")
            st.line_chart(trend)
            st.subheader("Booking statuses")
            st.bar_chart(frame.status.value_counts())
        with right:
            services = pd.read_csv(DATA_DIR / "services.csv")[["service_id", "service_name", "category"]]
            merged = frame.merge(services, on="service_id", how="left")
            st.subheader("Service categories")
            st.bar_chart(merged.category.fillna("Unknown").value_counts())
            st.subheader("Popular services")
            st.bar_chart(merged.service_name.fillna(merged.service_id).value_counts().head(8))


def _admin_bookings() -> None:
    st.title("Bookings"); st.caption("Pending bookings are listed first. Review the details before taking an action.")
    search, status = st.columns([2, 1])
    with search: query = st.text_input("Search bookings", placeholder="Booking ID, customer, provider, service")
    with status: selected_status = st.selectbox("Status", ["All", "Pending", "Confirmed", "Rejected", "In Progress", "Completed", "Cancelled"])
    page_size = st.selectbox("Rows per page", [25, 50, 100], index=1)
    page_number = st.number_input("Page", min_value=1, value=1, step=1)
    connection = _admin_connection()
    try:
        total = count_bookings(connection, st.session_state.auth_user_id, query, selected_status)
        rows = booking_rows(connection, st.session_state.auth_user_id, query, selected_status, page_size, (page_number - 1) * page_size)
    finally: connection.close()
    st.caption(f"Showing {len(rows)} of {total} matching records")
    if not rows:
        st.info("No bookings match the current filters."); return
    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
    st.subheader("Booking actions")
    selected_id = st.selectbox("View or manage booking", [row["booking_id"] for row in rows], format_func=lambda value: f"{value} · next action")
    selected = next(row for row in rows if row["booking_id"] == selected_id)
    with st.container(border=True):
        st.markdown(f"**{selected['booking_id']}** &nbsp; {_status_badge(selected['status'])}", unsafe_allow_html=True)
        st.caption(f"Customer {selected['customer_id']} · Provider {selected['provider_id']} · Service {selected['service_id']} · {selected['scheduled_date']} {selected['slot']} · {selected['area']} · PKR {selected['quoted_price_pkr']} · created {selected['booked_at']}")
        if selected.get("customer_reference_status") == "Orphaned historical reference":
            st.warning("Historical record: this booking references a customer profile that is no longer present. It is read-only; no payment or lifecycle mutation is permitted.")
        if selected.get("rejection_reason"):
            st.error(f"Rejection reason: {selected['rejection_reason']}")
        if selected.get("customer_reference_status") == "Orphaned historical reference":
            actions = ["View details"]
        elif selected["status"] == "Pending":
            actions = ["View details", "Accept booking", "Reject booking"]
        elif selected["status"] == "Confirmed":
            actions = ["View details", "Mark as completed"]
        else:
            actions = ["View details"]
        action = st.selectbox("Action", actions, key=f"booking_action_{selected_id}")
        reason = ""
        if action == "Reject booking":
            reason = st.text_area("Rejection reason (required)", key=f"reject_reason_{selected_id}", max_chars=500)
        if action != "View details":
            confirmed = st.checkbox("I confirm this booking status change.", key=f"confirm_booking_{selected_id}_{action}")
            if st.button(action, key=f"submit_booking_{selected_id}_{action}", type="primary"):
                target = {"Accept booking": STATUS_CONFIRMED, "Reject booking": STATUS_REJECTED, "Mark as completed": STATUS_COMPLETED}[action]
                connection = _admin_connection()
                try:
                    result = mutate_booking_status(connection, st.session_state.auth_user_id, selected_id, target, confirmed=confirmed, reason=reason)
                finally: connection.close()
                if result["success"]:
                    st.success(result["message"]); st.rerun()
                else: st.error(result["message"])
        else:
            st.info("This is a read-only detail view. Available actions are enabled only for valid lifecycle transitions.")


def _admin_customers() -> None:
    st.title("Customers"); st.caption("Sensitive fields are masked by default. Synthetic reference customers are kept separate from application accounts.")
    query, source = st.columns([2, 1])
    with query: search = st.text_input("Search customers", placeholder="Name, reference, area, or email")
    with source: selected = st.selectbox("Customer source", ["All", "Application", "Synthetic reference"])
    connection = _admin_connection()
    try: rows = customer_rows(connection, st.session_state.auth_user_id, search, selected)
    finally: connection.close()
    safe = [{**row, "email": _masked(row.get("email")), "phone": _masked(row.get("phone"))} for row in rows]
    if safe: st.dataframe(pd.DataFrame(safe), use_container_width=True, hide_index=True)
    else: st.info("No customer records match the current filters.")
    if rows:
        st.subheader("Booking history")
        chosen = st.selectbox("Select customer reference", [row["customer_id"] for row in rows])
        connection = _admin_connection()
        try: history = booking_rows(connection, st.session_state.auth_user_id, chosen, "All", 100, 0)
        finally: connection.close()
        st.dataframe(pd.DataFrame(history) if history else pd.DataFrame(columns=["booking_id", "status", "service_id", "scheduled_date"]), use_container_width=True, hide_index=True)


def _admin_providers() -> None:
    st.title("Providers"); st.caption("Provider records are read from the preserved CSV dataset. Provider management is a future enhancement.")
    providers = pd.read_csv(DATA_DIR / "providers.csv")
    query = st.text_input("Search providers", placeholder="Provider, service, area")
    verification = st.selectbox("Verification", ["All", "Verified", "Unverified"])
    if query.strip(): providers = providers[providers.astype(str).apply(lambda row: row.str.contains(query, case=False, regex=False).any(), axis=1)]
    if "verified" in providers.columns and verification != "All":
        expected = verification == "Verified"
        providers = providers[providers.verified.astype(str).str.lower().isin(["true", "1", "yes"]) == expected]
    st.dataframe(providers, use_container_width=True, hide_index=True)


def _admin_payments() -> None:
    st.title("Payments"); st.warning("All records in this view are simulated payments. No real money movement occurs.")
    connection = _admin_connection()
    try: rows = payment_rows(connection, st.session_state.auth_user_id)
    finally: connection.close()
    if rows: st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)
    else: st.info("No simulated payment records are available.")


def _admin_activity() -> None:
    st.title("Agent activity"); st.caption("Sanitized execution telemetry: prompts, emails, phone numbers, and credentials are not displayed.")
    events = read_trace_events(200)
    if not events: st.info("No agent activity has been recorded yet."); return
    rows = []
    for event in events:
        details = event.get("details", {})
        if event.get("event", "").startswith(("llm_", "tool_", "specialist_", "guardrail_")):
            rows.append({"timestamp": event.get("timestamp"), "event": event.get("event"), "provider": details.get("provider", details.get("llm_provider", "—")), "response_ms": details.get("duration_ms", details.get("latency_ms", "—")), "tool": details.get("tool", "—"), "failure": details.get("error_type", details.get("error", "—")), "fallback": "fallback" in str(event.get("event", "")).lower()})
    st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)


def _admin_audit() -> None:
    st.title("Audit logs"); st.caption("Persisted booking lifecycle audits and sanitized administrative access events.")
    connection = _admin_connection()
    try:
        booking_events = booking_audit_rows(connection, st.session_state.auth_user_id)
    finally: connection.close()
    if booking_events:
        st.subheader("Booking lifecycle")
        st.dataframe(pd.DataFrame(booking_events), use_container_width=True, hide_index=True)
    else:
        st.info("No persisted booking lifecycle events are available yet.")
    events = [event for event in read_trace_events(300) if event.get("event") == "admin_access"]
    st.subheader("Administrative access")
    if events: st.dataframe(pd.DataFrame([{**event.get("details", {}), "timestamp": event.get("timestamp"), "event_id": event.get("event_id")} for event in events]), use_container_width=True, hide_index=True)
    else: st.info("No administrative access events are available yet.")


def _admin_settings() -> None:
    st.title("Settings & security")
    st.success("Backend role checks are active for every dashboard read and booking lifecycle action.")
    st.subheader("Provision the first administrator")
    st.code("python scripts/provision_admin.py --user-id <VERIFIED_SUPABASE_AUTH_UUID>", language="bash")
    st.markdown("1. Create a normal Supabase Auth user with email verification enabled.\n2. Obtain that user’s UUID from the trusted Supabase dashboard or operator tooling.\n3. In a trusted environment, set `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY`.\n4. Run the command above. Never put credentials in source code or allow public admin registration.")
    st.info("Schema changes are versioned and operator-approved. Review and explicitly approve any future migration before running scripts/apply_supabase_migrations.py --apply.")


def _handle_auth_callback() -> None:
    """Exchange one PKCE callback code and remove it from the browser URL."""

    code = st.query_params.get("code")
    error = st.query_params.get("error_description") or st.query_params.get("error")
    if error:
        st.query_params.clear()
        st.error("Email verification or account recovery could not be completed. Please request a new link.")
        return
    if not code or st.session_state.get("auth_user_id"):
        return
    service = _auth_service()
    if service is None:
        return
    try:
        result = service.exchange_code_for_session(code)
        st.query_params.clear()
        user = result.get("user")
        email = getattr(user, "email", "") or st.session_state.get("auth_email", "")
        confirmed = _email_is_confirmed(user)
        _set_auth_session(result, email=email, email_confirmed=confirmed)
    except AuthError:
        st.query_params.clear()
        st.error("This authentication link has expired or was already used. Please sign in or request a new link.")


def _welcome() -> None:
    st.markdown('<div class="hero"><div class="eyebrow">Sahulat · everyday help, made simple</div><h1>Your trusted local service concierge.</h1><p>Find verified home services, discover health appointments, manage bookings, and get policy answers grounded in Sahulat’s help centre.</p></div>', unsafe_allow_html=True)
    st.markdown('<h2 class="section-title">Get started</h2>', unsafe_allow_html=True)
    if not st.session_state.get("admin_login") and st.button("Admin Login", key="open_admin_login"):
        st.session_state.admin_login = True; st.rerun()
    if st.session_state.get("admin_login"):
        st.subheader("Secure administrator login")
        st.caption("Administrators use the same Supabase Auth service. Admin access is granted only by the trusted provisioning script; there is no public admin registration.")
        with st.form("admin_sign_in_form"):
            email = st.text_input("Administrator email")
            password = st.text_input("Password", type="password")
            submitted = st.form_submit_button("Sign in as administrator", type="primary", use_container_width=True)
        if st.button("Back to customer access", key="back_customer_access"):
            st.session_state.admin_login = False; st.rerun()
        if submitted:
            service = _auth_service()
            if service:
                try:
                    result = service.sign_in(email, password)
                    if not _email_is_confirmed(result.get("user")):
                        st.error("Verify the administrator email before signing in."); return
                    _set_auth_session(result, email=email, email_confirmed=True)
                    if st.session_state.get("role") != "admin":
                        record_admin_access(result.get("user_id"), "login", "denied")
                        _logout(); st.error("This account is authenticated but is not provisioned as an administrator.")
                except AuthError as exc: st.error(str(exc))
        return
    mode = st.radio("Account access", ["Sign in", "Create account", "Activate Existing Account", "Reset password"], horizontal=True, label_visibility="collapsed")
    service = _auth_service()
    if service is None:
        st.info("Authentication is temporarily unavailable. The Supabase Auth settings and authentication database migration must be configured before customer access can continue.")
        return
    if mode == "Sign in":
        with st.form("sign_in_form"):
            st.subheader("Welcome back")
            email = st.text_input("Email address")
            password = st.text_input("Password", type="password")
            submitted = st.form_submit_button("Sign in", type="primary", use_container_width=True)
        if submitted:
            try:
                result = service.sign_in(email, password)
                user = result.get("user")
                confirmed = _email_is_confirmed(user)
                _set_auth_session(result, email=email, email_confirmed=confirmed)
            except AuthError as exc:
                st.error(str(exc))
    elif mode == "Activate Existing Account":
        st.info("Sign in with the verified email belonging to the existing Sahulat record. You will then be asked for the customer ID as a second ownership check.")
        with st.form("activate_sign_in_form"):
            email = st.text_input("Verified email address")
            password = st.text_input("Password", type="password")
            submitted = st.form_submit_button("Sign in to activate", type="primary", use_container_width=True)
        if submitted:
            try:
                result = service.sign_in(email, password)
                st.session_state.auth_intent = "activate_existing"
                user = result.get("user")
                _set_auth_session(result, email=email, email_confirmed=_email_is_confirmed(user))
            except AuthError as exc:
                st.error(str(exc))
    elif mode == "Reset password":
        with st.form("reset_password_form"):
            st.subheader("Reset your password")
            email = st.text_input("Email address")
            submitted = st.form_submit_button("Send reset email", type="primary", use_container_width=True)
        if submitted:
            try:
                service.reset_password(email)
                st.success("If an account exists for that email, a password reset message has been sent.")
            except AuthError as exc:
                st.error(str(exc))
    else:
        areas = sorted({area.strip() for value in pd.read_csv(DATA_DIR / "providers.csv")["areas_served"] for area in str(value).split(";") if area.strip()})
        with st.form("new_customer_form"):
            st.subheader("Create your Sahulat account")
            full_name = st.text_input("Full name *", help="Required")
            first, second = st.columns(2)
            with first: email = st.text_input("Email address *")
            with second: phone = st.text_input("Phone (optional)", help="Use 03XXXXXXXXX or +923XXXXXXXXX.")
            first, second = st.columns(2)
            with first: password = st.text_input("Password *", type="password", help="At least 8 characters")
            with second: confirm_password = st.text_input("Confirm password *", type="password")
            first, second = st.columns(2)
            with first: area = st.selectbox("Area", areas)
            with second: language = st.selectbox("Preferred language", ["English", "Roman Urdu"])
            submitted = st.form_submit_button("Create account", type="primary", use_container_width=True)
        if submitted:
            if not email.strip() or "@" not in email or len(password) < 8 or password != confirm_password or not full_name.strip():
                st.error("Enter a valid email, full name, and matching passwords of at least 8 characters.")
            else:
                try:
                    result = service.sign_up(email, password, {"full_name": full_name.strip()})
                    profile = {"full_name": full_name, "area": area, "email": email, "phone": phone, "preferred_language": language}
                    if not result.get("is_new_user", True):
                        st.info("An account with this email already exists. Sign in or use Activate Existing Account.")
                        return
                    st.session_state.pending_profile = profile
                    st.session_state.auth_intent = "new_registration"
                    if result.get("user_id"):
                        _persist_registration_intent(result["user_id"], profile)
                    if result.get("user_id") and result.get("session"):
                        user = result.get("user")
                        _set_auth_session(result, email=email, email_confirmed=_email_is_confirmed(user))
                    else:
                        st.success("Account created. Verify your email, then return here to sign in and finish setup.")
                except AuthError as exc:
                    st.error(str(exc))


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
        prepared = prepare_booking_action(st.session_state.session_id, st.session_state.customer_id, provider.provider_id, service.service_id, selected_date, slot, selection["area"], int(quote), DB_PATH, st.session_state.auth_user_id)
        if prepared["success"]: st.session_state.pending_booking = {"action_id": prepared["data"]["action_id"], "summary": prepared["data"]["summary"], "payload": {"customer_id": st.session_state.customer_id, "provider_id": provider.provider_id, "service_id": service.service_id, "date": selected_date, "slot": slot, "area": selection["area"], "quoted_price_pkr": int(quote)}}
        else: st.error(prepared["message"])
    pending = st.session_state.pending_booking
    if pending:
        st.warning(pending["summary"])
        if st.button("Confirm and create booking", type="primary", use_container_width=True):
            confirmed = confirm_pending_action(st.session_state.session_id, pending["action_id"], "confirm", DB_PATH, st.session_state.auth_user_id)
            if confirmed["success"]:
                created = create_booking(**pending["payload"], confirmed=True, db_path=DB_PATH, session_id=st.session_state.session_id, confirmation_id=pending["action_id"], auth_user_id=st.session_state.auth_user_id)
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
                    result = agent.handle(prompt, session_id=st.session_state.session_id, db_path=str(DB_PATH), active_customer_id=st.session_state.customer_id, authenticated_user_id=st.session_state.auth_user_id, conversation_history=previous_messages,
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
    _backbar("Home"); st.title("My Bookings")
    refresh_left, refresh_right = st.columns([5, 1])
    with refresh_right:
        if st.button("Refresh", key="refresh_customer_bookings"): st.rerun()
    history = retrieve_booking_history(st.session_state.customer_id, db_path=DB_PATH, auth_user_id=st.session_state.auth_user_id)
    if not history["success"]: st.error(history["message"]); return
    bookings = history["data"]["app_bookings"]; payments_result = retrieve_simulated_payments(st.session_state.customer_id, db_path=DB_PATH, auth_user_id=st.session_state.auth_user_id); paid_booking_ids = {item["booking_id"] for item in payments_result.get("data", {}).get("payments", [])}
    if not bookings: st.info("You do not have app-created bookings yet."); return
    status_copy = {"Pending": "Awaiting admin approval", "Confirmed": "Booking accepted", "Rejected": "Booking declined", "Completed": "Service delivered", "Cancelled": "Booking cancelled", "In Progress": "Service in progress"}
    for booking in bookings:
        with st.container(border=True):
            status_text = status_copy.get(booking["status"], booking["status"])
            st.markdown(f"### {booking['booking_id']} &nbsp; {_status_badge(booking['status'])}", unsafe_allow_html=True); st.caption(status_text); st.write(f"Service {booking['service_id']} with provider {booking['provider_id']} · {booking['scheduled_date']} at {booking['slot']} · PKR {booking['quoted_price_pkr']}")
            if booking.get("status") == "Rejected" and booking.get("rejection_reason"):
                st.error(f"Rejection reason: {booking['rejection_reason']}")
            if booking["booking_id"] in paid_booking_ids: st.caption("Payment status: simulated payment recorded")
            elif booking["origin"] == "app_created":
                st.caption("Payment status: not simulated")
                if st.button("Prepare simulated payment", key=f"pay_{booking['booking_id']}"):
                    prepared = prepare_payment_action(st.session_state.session_id, booking["booking_id"], st.session_state.customer_id, int(booking["quoted_price_pkr"]), db_path=DB_PATH, auth_user_id=st.session_state.auth_user_id)
                    if prepared["success"]: st.session_state.pending_payment = {"action_id": prepared["data"]["action_id"], "booking_id": booking["booking_id"], "amount_pkr": int(booking["quoted_price_pkr"]), "summary": prepared["data"]["summary"]}
                    else: st.error(prepared["message"])
                pending_payment = st.session_state.get("pending_payment")
                if pending_payment and pending_payment["booking_id"] == booking["booking_id"]:
                    st.warning(pending_payment["summary"])
                    if st.button("Confirm simulated payment", key=f"confirm_pay_{booking['booking_id']}"):
                        confirmed = confirm_pending_action(st.session_state.session_id, pending_payment["action_id"], "confirm", DB_PATH, st.session_state.auth_user_id)
                        if confirmed["success"]:
                            paid = simulate_wallet_charge(booking["booking_id"], st.session_state.customer_id, pending_payment["amount_pkr"], True, st.session_state.session_id, db_path=DB_PATH, confirmation_id=pending_payment["action_id"], auth_user_id=st.session_state.auth_user_id)
                            if paid["success"]: st.session_state.pending_payment = None; st.success("Simulated payment recorded. No real money was moved.")
                            else: st.error(paid["message"])
                        else: st.error(confirmed["message"])
            if booking["status"] in {"Pending", "In Progress"}:
                if st.button("Prepare cancellation", key=f"cancel_{booking['booking_id']}"):
                    prepared = prepare_cancellation_action(st.session_state.session_id, booking["booking_id"], st.session_state.customer_id, DB_PATH, st.session_state.auth_user_id)
                    if prepared["success"]: st.session_state.pending_cancel = {"action_id": prepared["data"]["action_id"], "booking_id": booking["booking_id"], "summary": prepared["data"]["summary"]}
                pending = st.session_state.get("pending_cancel")
                if pending and pending["booking_id"] == booking["booking_id"]:
                    st.warning(pending["summary"])
                    if st.button("Confirm cancellation", key=f"confirm_cancel_{booking['booking_id']}"):
                        confirmed = confirm_pending_action(st.session_state.session_id, pending["action_id"], "confirm", DB_PATH, st.session_state.auth_user_id)
                        if confirmed["success"]:
                            result = cancel_booking(booking["booking_id"], st.session_state.customer_id, True, DB_PATH, st.session_state.session_id, pending["action_id"], st.session_state.auth_user_id); st.success(result["message"] if result["success"] else result["message"])


def _help() -> None:
    _backbar("Home"); st.title("Help & Support"); st.caption("Answers come from the supplied Sahulat policy FAQ."); query = st.text_input("Search the Help Centre", placeholder="refunds, cancellation, payment, safety...")
    if query:
        result = retrieve_policy(query); st.info(result["data"]["answer"] if result.get("success") else result["message"])
    else: st.markdown('<div class="card"><h3>Need a clear answer?</h3><p>Search refunds, cancellation, pricing, accepted payment methods, safety, or support hours.</p></div>', unsafe_allow_html=True)
    if st.button("Ask AI Concierge about this"): _route("AI Concierge")


def main() -> None:
    st.set_page_config(page_title="Sahulat AI Concierge", page_icon="✦", layout="wide", initial_sidebar_state="collapsed"); _init_state(); _styles()
    if DATABASE_CONFIGURATION_ERROR:
        st.error("Sahulat's database configuration is incomplete. Add the required database settings and restart the app.")
        return
    _handle_auth_callback()
    if st.session_state.get("auth_user_id") and not _refresh_auth_session():
        return
    # Keep the admin application separate from customer routing. The role is
    # checked again inside _admin_access on every rerun and every data read.
    if st.session_state.get("auth_user_id") and st.session_state.get("role") == "admin":
        _admin_access()
        return
    if not st.session_state.customer_id:
        if st.session_state.get("auth_user_id"):
            _account_recovery()
        else:
            _welcome()
        return
    _nav(); page = st.session_state.page
    pages = {"Home": _home, "Services": _services, "Provider Details": _provider_details, "Booking": _booking, "Confirmation": _confirmation, "AI Concierge": _ai_concierge, "My Bookings": _bookings, "Help & Support": _help, "Admin Access": _admin_access}
    try:
        pages.get(page, _home)()
    except DatabaseConnectionError:
        st.error("Sahulat's database is temporarily unavailable. Please try again shortly.")


if __name__ == "__main__": main()
