"""
AML Intelligence Platform — application entry point.

Handles authentication and hosts the grouped, role-aware navigation for
every module (Command Center, Investigation, Alerts, Cases, Network
Intelligence, AI Intelligence, Detection Engine, Compliance, Administration).
Each module lives in its own file under pages/ and is re-usable/testable in
isolation; this file only wires auth + navigation + the global AI Assistant
widget together.

Run with:  streamlit run dashboard.py
"""

import streamlit as st

from core import ui
from core import auth
from chatbot import get_gemini_response

st.set_page_config(
    page_title="AML Intelligence Platform",
    page_icon=":material/security:",
    layout="wide",
    # "auto" (not "expanded") so Streamlit starts the sidebar collapsed on
    # narrow/mobile viewports instead of covering the whole screen with nav.
    initial_sidebar_state="auto",
)

ui.init_app()
ui.apply_theme()


# ---------------------------------------------------------------------------
# Auth wall
# ---------------------------------------------------------------------------

def render_login() -> None:
    st.markdown("<div style='height:28px'></div>", unsafe_allow_html=True)

    with st.container(key="login_page_wrap"):
        with st.container(key="login_shell"):
            left, right = st.columns([1.05, 0.95], gap="medium")

            with left:
                with st.container(key="login_form_panel"):
                    st.markdown(
                        """
                        <div class="login-crest">
                          <div class="login-brand">
                            <svg xmlns="http://www.w3.org/2000/svg" width="36" height="36" viewBox="0 0 24 24" fill="none" stroke="var(--primary)" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round">
                              <path d="M12 2 4 5v6c0 5.2 3.4 9.4 8 11 4.6-1.6 8-5.8 8-11V5z"></path>
                              <path d="m8.5 12 2.4 2.4L16 9.5" stroke="var(--royal-gold)"></path>
                            </svg>
                            <div>
                              <div class="login-brand-title">AML Intelligence Platform</div>
                              <div class="login-brand-sub">Financial Crime Investigation Suite</div>
                            </div>
                          </div>
                        </div>
                        <h2 class="login-heading">Sign in to your workspace</h2>
                        <p class="login-subheading">Monitor transactions, triage alerts and manage investigations from one console — trusted by compliance teams for board-grade oversight.</p>
                        """,
                        unsafe_allow_html=True,
                    )

                    tab_login, tab_signup, tab_demo = st.tabs([
                        ":material/lock: Login", ":material/edit_document: Sign up", ":material/info: Demo Credentials",
                    ])

                    with tab_login:
                        with st.form("login_form", clear_on_submit=False):
                            username = st.text_input("Username")
                            password = st.text_input("Password", type="password")
                            submitted = st.form_submit_button("Login", type="primary", use_container_width=True)

                        if submitted:
                            ok, msg = auth.authenticate(username, password)
                            if ok:
                                auth.login_session(username.strip().lower())
                                st.success(msg)
                                st.rerun()
                            else:
                                st.error(msg)

                    with tab_signup:
                        st.caption("Self-service sign-up grants read-only Viewer / Auditor access. "
                                   "An administrator must upgrade your role for investigative access.")
                        with st.form("signup_form", clear_on_submit=False):
                            new_full_name = st.text_input("Full name")
                            new_username = st.text_input("Choose a username")
                            new_email = st.text_input("Email")
                            new_password = st.text_input("Choose a password (min. 8 characters)", type="password")
                            signup = st.form_submit_button("Create account", use_container_width=True)

                        if signup:
                            ok, msg = auth.register_self_service(new_username, new_password, new_full_name, new_email)
                            if ok:
                                st.success(msg + " Please log in from the Login tab.")
                            else:
                                st.error(msg)

                    with tab_demo:
                        st.caption("This is a demonstration deployment. Use any of the seeded demo accounts below "
                                   "(one per role) to explore role-based access control.")
                        st.dataframe(
                            {
                                "Role": ["Administrator", "AML Manager", "AML Analyst", "Investigator", "Viewer / Auditor"],
                                "Username": ["admin", "manager", "analyst", "investigator", "viewer"],
                                "Password": ["Admin@12345", "Manager@12345", "Analyst@12345", "Investigator@12345", "Viewer@12345"],
                            },
                            use_container_width=True, hide_index=True,
                        )

                    st.markdown(
                        """
                        <div class="login-trust-row">
                          <span class="login-trust-chip"><svg xmlns="http://www.w3.org/2000/svg" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="3" y="11" width="18" height="10" rx="2"></rect><path d="M7 11V7a5 5 0 0 1 10 0v4"></path></svg> AES-256 Encrypted</span>
                          <span class="login-trust-chip"><svg xmlns="http://www.w3.org/2000/svg" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M12 2 4 5v6c0 5.2 3.4 9.4 8 11 4.6-1.6 8-5.8 8-11V5z"></path></svg> SOC 2 Aligned Controls</span>
                          <span class="login-trust-chip"><svg xmlns="http://www.w3.org/2000/svg" width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="9"></circle><path d="M12 7v5l3 3"></path></svg> 24/7 Monitoring</span>
                        </div>
                        """,
                        unsafe_allow_html=True,
                    )

            with right:
                with st.container(key="login_media_col"):
                    st.markdown(
                        f"""
                        <div class="login-media-panel">
                          <div class="login-corner-ribbon">PREMIUM SUITE</div>
                          <video autoplay muted loop playsinline poster="{ui.HERO_IMAGE_LIGHT}">
                            <source src="{ui.HERO_VIDEO}" type="video/mp4">
                          </video>
                          <div class="login-media-overlay">
                            <span class="tag">● LIVE RISK MONITORING</span>
                            <h3>See risk before it becomes a loss</h3>
                            <p>Real-time transaction monitoring, graph-based network intelligence, and AI-assisted
                            investigation — in one platform built for compliance teams.</p>
                            <div class="login-kpi-row">
                              <div class="login-kpi-card">
                                <div class="login-kpi-value">$2.4B+</div>
                                <div class="login-kpi-label">Monitored Daily</div>
                              </div>
                              <div class="login-kpi-card">
                                <div class="login-kpi-value">50K+</div>
                                <div class="login-kpi-label">Entities Screened</div>
                              </div>
                              <div class="login-kpi-card">
                                <div class="login-kpi-value">99.9%</div>
                                <div class="login-kpi-label">Platform Uptime</div>
                              </div>
                            </div>
                          </div>
                        </div>
                        """,
                        unsafe_allow_html=True,
                    )
                    st.markdown(demo_ribbon_html(), unsafe_allow_html=True)

    st.markdown(
        '<div class="app-footer">AML INTELLIGENCE PLATFORM · DEMO DEPLOYMENT · '
        'SIMULATED DATA ONLY</div>', unsafe_allow_html=True,
    )


def demo_ribbon_html() -> str:
    return (
        '<div style="margin-top:14px;display:flex;align-items:center;gap:8px;'
        'font-family:\'JetBrains Mono\',monospace;font-size:0.7rem;color:var(--text-muted);">'
        '🔒 All data shown after sign-in is synthetic demo data, generated locally.</div>'
    )


if not ui.require_login():
    render_login()
    st.stop()


# ---------------------------------------------------------------------------
# Role-aware navigation
# ---------------------------------------------------------------------------

role = auth.current_role()


def _allowed(perm: str) -> bool:
    return auth.has_permission(role, perm)


nav: dict[str, list] = {
    "Command Center": [
        st.Page("pages/command_center.py", title="Command Center", icon=":material/space_dashboard:", default=True),
    ],
    "Investigation": [
        st.Page("pages/entity_search.py", title="Entity Search", icon=":material/search:"),
        st.Page("pages/customer_360.py", title="Customer & Account 360", icon=":material/badge:"),
        st.Page("pages/transaction_investigation.py", title="Transaction Intelligence", icon=":material/receipt_long:"),
    ],
    "Alerts": [
        st.Page("pages/alert_center.py", title="Alert Center", icon=":material/notifications_active:"),
    ],
    "Cases": [
        st.Page("pages/case_management.py", title="Case Management", icon=":material/work:"),
    ],
    "Network Intelligence": [
        st.Page("pages/network_intelligence.py", title="Network Intelligence", icon=":material/hub:"),
    ] + ([st.Page("pages/cypher_explorer.py", title="Cypher Query Explorer", icon=":material/terminal:")]
         if _allowed("run_cypher_queries") else []),
    "AI Intelligence": [
        st.Page("pages/ai_assistant.py", title="AI Investigation Assistant", icon=":material/smart_toy:"),
    ],
    "Detection Engine": [
        st.Page("pages/live_monitor.py", title="Live Transaction Monitor", icon=":material/monitoring:"),
        st.Page("pages/rules_engine.py", title="Rules & Risk Engine", icon=":material/rule_settings:"),
    ],
    "Compliance": [
        st.Page("pages/kyc_risk.py", title="KYC & Risk Profile", icon=":material/fingerprint:"),
        st.Page("pages/reports.py", title="Reporting Center", icon=":material/description:"),
        st.Page("pages/notifications.py", title="Notifications", icon=":material/inbox:"),
    ],
}

admin_pages = []
if _allowed("manage_users"):
    admin_pages.append(st.Page("pages/admin_users.py", title="Users & Roles", icon=":material/manage_accounts:"))
if _allowed("view_audit_log"):
    admin_pages.append(st.Page("pages/audit_logs.py", title="Audit Logs", icon=":material/history:"))
if _allowed("manage_system"):
    admin_pages.append(st.Page("pages/system_health.py", title="System Health", icon=":material/monitor_heart:"))
if _allowed("import_data"):
    admin_pages.append(st.Page("pages/data_ingestion.py", title="Data Ingestion", icon=":material/upload_file:"))
if admin_pages:
    nav["Administration"] = admin_pages

pg = st.navigation(nav)

ui.render_sidebar()

pg.run()


# ---------------------------------------------------------------------------
# Global floating AI Assistant (available on every page)
# ---------------------------------------------------------------------------

with st.popover(":material/smart_toy:", use_container_width=False):
    st.markdown("""
    <div class="chatbot-header">
        <div class="chatbot-header-left">
            <div class="chatbot-avatar">
                <svg xmlns="http://www.w3.org/2000/svg" width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="var(--primary)" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
                    <path d="M12 8V4H8"/><rect width="16" height="12" x="4" y="8" rx="2"/>
                    <path d="M2 14h2"/><path d="M20 14h2"/><path d="M15 13v2"/><path d="M9 13v2"/>
                </svg>
            </div>
            <div>
                <p class="chatbot-title">AI Investigation Assistant</p>
                <p class="chatbot-status"><span class="chatbot-online-dot"></span> Powered by Gemini · decision support only</p>
            </div>
        </div>
    </div>
    """, unsafe_allow_html=True)

    if "chat_history" not in st.session_state:
        st.session_state.chat_history = []

    _, clear_col = st.columns([5, 1])
    with clear_col:
        if st.button(":material/delete:", key="fab_clear_chat", type="secondary"):
            st.session_state.chat_history = []
            st.rerun()

    active_prompt = None
    st.markdown('<p style="font-size:0.7rem;color:var(--text-muted);text-transform:uppercase;'
               'letter-spacing:1.5px;margin:4px 0 8px;">Quick Actions</p>', unsafe_allow_html=True)
    chip_c1, chip_c2 = st.columns(2)
    with chip_c1:
        if st.button(":material/travel_explore: PageRank", key="fab_chip1", use_container_width=True):
            active_prompt = "Explain how PageRank helps detect high-risk money laundering entities."
    with chip_c2:
        if st.button(":material/hub: WCC Clusters", key="fab_chip2", use_container_width=True):
            active_prompt = "What is Weakly Connected Components (WCC) and how does it group fraud rings?"
    chip_c3, chip_c4 = st.columns(2)
    with chip_c3:
        if st.button(":material/all_inclusive: Cycles", key="fab_chip3", use_container_width=True):
            active_prompt = "How does cycle detection identify circular money laundering loops?"
    with chip_c4:
        if st.button(":material/speed: Risk Scoring", key="fab_chip4", use_container_width=True):
            active_prompt = "How is the composite risk score (rule + behavioral + ML + network) calculated on this platform?"

    st.markdown("<hr style='border:none;border-top:1px solid var(--glass-border);margin:8px 0;'>", unsafe_allow_html=True)

    if not st.session_state.chat_history and not active_prompt:
        st.markdown("""
        <div class="chatbot-empty-state">
            <p style="color:var(--text-muted);font-size:0.82rem;margin:0;">Ask about graph analytics, risk scoring, or open the AI Investigation Assistant page for case-grounded Q&A.</p>
        </div>
        """, unsafe_allow_html=True)
    else:
        for message in st.session_state.chat_history:
            with st.chat_message(message["role"]):
                st.write(message["content"])

    if fab_user_input := st.chat_input("Ask a question...", key="fab_chat_input"):
        active_prompt = fab_user_input

    if active_prompt:
        st.session_state.chat_history.append({"role": "user", "content": active_prompt})
        with st.chat_message("user"):
            st.write(active_prompt)
        with st.chat_message("assistant"):
            with st.spinner("Analyzing..."):
                response = get_gemini_response(st.session_state.chat_history[:-1], active_prompt)
                st.write(response)
        st.session_state.chat_history.append({"role": "assistant", "content": response})
        st.rerun()
