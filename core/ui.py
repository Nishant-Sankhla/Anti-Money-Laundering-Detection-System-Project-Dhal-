"""Shared UI chrome: theming, auth gate, sidebar, badges and small formatting
helpers used across every page so the platform looks and behaves as one
consistent product instead of 16 disconnected scripts."""

import os
import streamlit as st
import pandas as pd

from core import db
from core import auth
from core import notifications as notif


# Clean, enterprise "fintech" palette — one confident indigo accent over a
# neutral slate/gray scale, replacing the earlier neon-purple glassmorphism
# identity. Dark mode is a proper deep-navy enterprise theme (Stripe/Mercury/
# Brex-style), not a glow-heavy cyberpunk variant.
CSS_LIGHT = """
:root {
    --bg-base: #F5F6F8;
    --bg-elevated: #FFFFFF;
    --glass-surface: #FFFFFF;
    --glass-border: #E4E7EC;
    --primary: #4F46E5;
    --primary-strong: #4338CA;
    --secondary: #6366F1;
    --tertiary: #0EA5E9;
    --positive: #15803D;
    --warning: #B45309;
    --danger: #B91C1C;
    --text-main: #0F1729;
    --text-secondary: #4B5568;
    --text-muted: #94A0B4;
    --shadow-sm: 0 1px 2px rgba(16, 24, 40, 0.06);
    --shadow-md: 0 4px 16px rgba(16, 24, 40, 0.08);
    --shadow-lg: 0 12px 32px rgba(16, 24, 40, 0.12);
}
"""

CSS_DARK = """
:root {
    --bg-base: #0A0F1E;
    --bg-elevated: #121A2E;
    --glass-surface: #121A2E;
    --glass-border: #232E48;
    --primary: #6366F1;
    --primary-strong: #818CF8;
    --secondary: #818CF8;
    --tertiary: #38BDF8;
    --positive: #34D399;
    --warning: #FBBF24;
    --danger: #F87171;
    --text-main: #EEF2FF;
    --text-secondary: #A3AECB;
    --text-muted: #6B7690;
    --shadow-sm: 0 1px 2px rgba(0, 0, 0, 0.4);
    --shadow-md: 0 8px 24px rgba(0, 0, 0, 0.45);
    --shadow-lg: 0 20px 48px rgba(0, 0, 0, 0.55);
}
"""

PLOT_COLORS_LIGHT = dict(primary="#4F46E5", secondary="#6366F1", tertiary="#0EA5E9",
                          safe="#94A3B8", warning="#B45309", danger="#B91C1C")
PLOT_COLORS_DARK = dict(primary="#818CF8", secondary="#6366F1", tertiary="#38BDF8",
                         safe="#475569", warning="#FBBF24", danger="#F87171")

# Verified, hotlink-safe free-license assets (Pexels CDN images / Mixkit CDN
# video — both serve permanent, cacheable URLs intended for embedding).
HERO_IMAGE_LIGHT = "https://images.pexels.com/photos/30004067/pexels-photo-30004067.jpeg?auto=compress&cs=tinysrgb&w=1600"
HERO_IMAGE_DARK = "https://images.pexels.com/photos/28428591/pexels-photo-28428591.jpeg?auto=compress&cs=tinysrgb&w=1600"
HERO_VIDEO = "https://assets.mixkit.co/videos/9607/9607-720.mp4"

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def plot_colors() -> dict:
    return PLOT_COLORS_DARK if st.session_state.get("theme", "dark") == "dark" else PLOT_COLORS_LIGHT


def init_app() -> None:
    """Idempotent one-time bootstrap: DB schema, legacy user import, demo
    user seeding and demo transaction data. Safe to call on every page."""
    if st.session_state.get("_app_initialized"):
        return
    db.init_db()
    auth.migrate_legacy_users_json()
    auth.seed_default_users()
    from core import demo_data
    demo_data.seed_demo_data()
    st.session_state["_app_initialized"] = True


@st.cache_data(show_spinner=False)
def _load_stylesheet() -> str:
    """style.css read once per server process instead of on every rerun.
    This repo's working copy lives inside a OneDrive-synced folder, where the
    cloud-sync filter adds real latency to disk reads — re-opening the file
    on every button click / tab switch was measurably slowing the whole app."""
    style_path = os.path.join(_ROOT, "style.css")
    try:
        with open(style_path, "r", encoding="utf-8") as f:
            return f.read()
    except FileNotFoundError:
        return ""


def apply_theme() -> None:
    if "theme" not in st.session_state:
        st.session_state.theme = "light"
    active_css = CSS_DARK if st.session_state.theme == "dark" else CSS_LIGHT
    st.markdown(f"<style>{active_css}\n{_load_stylesheet()}</style>", unsafe_allow_html=True)


def require_login() -> bool:
    return auth.is_authenticated()


@st.cache_resource(show_spinner="Building transaction graph & risk models...")
def _build_engine_context(tx_count: int):
    from core import network_intel as ni
    from core import risk_engine
    all_tx = ni.load_transactions_df()
    G = ni.build_graph(all_tx)
    pagerank = ni.pagerank_scores(G)
    model = risk_engine.fit_anomaly_model(all_tx)
    return all_tx, G, pagerank, model


def get_engine_context():
    """Cached (all_tx, graph, pagerank, anomaly_model) tuple shared across
    pages so the graph/ML model aren't rebuilt on every navigation."""
    tx_count = db.query_one("SELECT COUNT(*) AS c FROM transactions")["c"]
    return _build_engine_context(tx_count)


def guard(perm: str = None, page_title: str = "") -> bool:
    """Call at the top of every page. Returns False (and renders nothing
    further) if the user is not logged in or lacks the given permission."""
    if not require_login():
        st.error(":material/lock: Please log in from the Command Center to access the platform.")
        st.stop()
    if perm and not auth.has_permission(auth.current_role(), perm):
        st.error(f":material/block: Your role ({auth.ROLE_LABELS.get(auth.current_role(), auth.current_role())}) "
                 f"does not have access to **{page_title or perm}**.")
        st.stop()
    return True


# ---------------------------------------------------------------------------
# Sidebar chrome
# ---------------------------------------------------------------------------

def render_sidebar() -> None:
    user = auth.current_user()
    with st.sidebar:
        st.markdown(
            """
            <div style="display:flex;align-items:center;gap:10px;margin-bottom:4px;">
              <svg xmlns="http://www.w3.org/2000/svg" width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="var(--primary)" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">
                <polygon points="12 2 22 8.5 22 15.5 12 22 2 15.5 2 8.5 12 2"></polygon>
                <line x1="12" y1="22" x2="12" y2="15.5"></line>
                <polyline points="22 8.5 12 15.5 2 8.5"></polyline>
                <polyline points="2 15.5 12 8.5 22 15.5"></polyline>
                <line x1="12" y1="2" x2="12" y2="8.5"></line>
                <circle cx="12" cy="12" r="1.5" fill="var(--primary)"></circle>
              </svg>
              <div>
                <div style="font-family:'Plus Jakarta Sans',sans-serif;font-size:1.02rem;font-weight:800;color:var(--primary);letter-spacing:-0.3px;line-height:1.1;">AML INTELLIGENCE</div>
                <div style="font-size:0.62rem;color:var(--text-muted);letter-spacing:1.5px;">FRAUD INVESTIGATION PLATFORM</div>
              </div>
            </div>
            """,
            unsafe_allow_html=True,
        )
        st.markdown(demo_badge_html(), unsafe_allow_html=True)
        st.markdown("---")

        if user:
            unread = notif.unread_count(user["username"], user["role"])
            bell = f"🔔 {unread} new" if unread else "No new alerts"
            st.markdown(
                f"""<div style="font-size:0.82rem;color:var(--text-main);font-weight:600;">{user['full_name'] or user['username']}</div>
                <div style="font-size:0.72rem;color:var(--text-muted);margin-bottom:6px;">{auth.ROLE_LABELS.get(user['role'], user['role'])} · {bell}</div>""",
                unsafe_allow_html=True,
            )
            c1, c2 = st.columns(2)
            with c1:
                if st.button(":material/contrast: Theme", use_container_width=True, key="sb_theme_toggle"):
                    st.session_state.theme = "light" if st.session_state.theme == "dark" else "dark"
                    st.rerun()
            with c2:
                if st.button(":material/logout: Logout", use_container_width=True, key="sb_logout"):
                    auth.logout_session()
                    st.rerun()
        st.markdown("---")
        st.caption("Neo4j / NetworkX graph engine · SQLite case store · Gemini AI assistant")


def demo_badge_html() -> str:
    return (
        '<div style="display:inline-flex;align-items:center;gap:6px;font-family:\'JetBrains Mono\',monospace;'
        'font-size:0.68rem;letter-spacing:1px;color:var(--warning);background:rgba(180,83,9,0.08);'
        'border:1px solid rgba(180,83,9,0.25);padding:4px 10px;border-radius:8px;">'
        '<span style="width:6px;height:6px;border-radius:50%;background:var(--warning);display:inline-block;"></span>'
        'DEMO / SIMULATED DATA</div>'
    )


def page_header(title: str, subtitle: str = "") -> None:
    st.markdown(
        f"""<h1 style='font-family:"Plus Jakarta Sans",sans-serif;font-size:1.9rem;font-weight:800;
        color:var(--text-main);margin:0;letter-spacing:-0.8px;'>{title}</h1>
        <p style='color:var(--text-secondary);font-size:0.85rem;margin:6px 0 26px 0;'>{subtitle}</p>""",
        unsafe_allow_html=True,
    )


def hero_banner(eyebrow: str, title: str, subtitle: str = "", image: str = None) -> None:
    """A dark, image-backed hero strip used at the top of a handful of
    flagship pages (Command Center, Network Intelligence) to give the
    platform a designed, premium entry point instead of starting cold on a
    metric grid — independent of the light/dark theme toggle underneath it."""
    img = image or HERO_IMAGE_DARK
    st.markdown(
        f"""
        <div class="hero-banner" style="background-image: linear-gradient(120deg, rgba(10,15,30,0.94) 0%, rgba(10,15,30,0.75) 55%, rgba(10,15,30,0.55) 100%), url('{img}');">
          <div class="hero-eyebrow">{eyebrow}</div>
          <div class="hero-title">{title}</div>
          <div class="hero-subtitle">{subtitle}</div>
        </div>
        """,
        unsafe_allow_html=True,
    )


# ---------------------------------------------------------------------------
# Badges & formatting
# ---------------------------------------------------------------------------

_LEVEL_CLASS = {"CRITICAL": "critical", "HIGH": "high", "MEDIUM": "medium", "LOW": "low"}


def risk_badge(level: str) -> str:
    cls = _LEVEL_CLASS.get((level or "").upper(), "low")
    return f'<span class="risk-badge risk-{cls}">{(level or "LOW").upper()}</span>'


def status_badge(status: str) -> str:
    key = (status or "").upper().replace(" ", "_")
    palette = {
        "NEW": "info", "OPEN": "info", "ASSIGNED": "info",
        "UNDER_REVIEW": "warn", "INVESTIGATING": "warn", "PENDING_REVIEW": "warn", "ESCALATED": "critical",
        "RESOLVED": "ok", "CLOSED": "ok", "FALSE_POSITIVE": "muted",
    }
    cls = palette.get(key, "muted")
    return f'<span class="status-badge status-{cls}">{(status or "").upper()}</span>'


def fmt_money(x, currency="$") -> str:
    try:
        return f"{currency}{float(x):,.0f}"
    except (TypeError, ValueError):
        return f"{currency}0"


def fmt_dt(x) -> str:
    try:
        return pd.to_datetime(x).strftime("%Y-%m-%d %H:%M")
    except Exception:
        return str(x) if x else "—"


def render_neo4j_account_panel(account_id: str, heading: str = "Network Relationships (Neo4j)") -> None:
    """Shared Neo4j relationship panel used by Entity Search, Customer 360,
    Alert Center and Case Management — one implementation instead of the
    same fetch/render logic duplicated across four pages. Degrades to a
    clear notice (never a crash) when Neo4j isn't reachable."""
    from core import neo4j_client as n4j

    st.markdown(f'<p class="section-title">{heading}</p>', unsafe_allow_html=True)
    ok, err = n4j.is_available()
    if not ok:
        st.caption(f"Neo4j not connected — showing NetworkX-derived relationships elsewhere on this page. ({err or 'no server reachable'})")
        return

    try:
        rel = n4j.get_account_relationships(account_id)
        risk = n4j.calculate_network_risk_indicators(account_id)
    except n4j.Neo4jUnavailable as e:
        st.caption(f"Neo4j query failed: {e}")
        return

    if not rel:
        st.caption("This account is not yet present in the Neo4j graph — sync from Administration → System Health.")
        return

    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Outgoing (Cypher)", f"{rel['outgoing_tx_count']}", fmt_money(rel["outgoing_amount"]))
    c2.metric("Incoming (Cypher)", f"{rel['incoming_tx_count']}", fmt_money(rel["incoming_amount"]))
    c3.metric("Degree", risk["degree"] if risk else "—")
    c4.metric("On Circular Path", "Yes" if risk and risk["in_cycle"] else "No")

    rc1, rc2 = st.columns(2)
    with rc1:
        st.caption("Sends to (Cypher):")
        st.write(", ".join(rel["sends_to"]) or "None")
    with rc2:
        st.caption("Receives from (Cypher):")
        st.write(", ".join(rel["receives_from"]) or "None")

    if risk and risk["high_risk_neighbor_count"]:
        st.markdown(
            f'<div class="reason-chip">{risk["high_risk_neighbor_count"]} connected account(s) are HIGH/CRITICAL '
            f'risk (avg. neighbor risk score {risk["avg_neighbor_risk_score"]:.0f}).</div>',
            unsafe_allow_html=True,
        )


def empty_state(message: str, icon: str = None) -> None:
    """`icon` is accepted for backward compatibility but ignored — Streamlit's
    `:material/x:` shortcode only resolves inside native widget parameters,
    not inside raw injected HTML, so a fixed inline SVG is used instead."""
    st.markdown(
        f"""<div style="text-align:center;padding:44px 20px;color:var(--text-muted);">
        <svg xmlns="http://www.w3.org/2000/svg" width="30" height="30" viewBox="0 0 24 24" fill="none"
             stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"
             style="opacity:0.45;margin-bottom:8px;">
          <path d="M22 12h-6l-2 3h-4l-2-3H2"></path>
          <path d="M5.45 5.11 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11z"></path>
        </svg>
        <div style="font-size:0.88rem;">{message}</div></div>""",
        unsafe_allow_html=True,
    )
