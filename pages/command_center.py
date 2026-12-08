"""Executive Command Center — the platform's home page: KPI overview,
detection trend charts, and (preserved from the original build) bulk
PaySim-scale transaction monitoring analytics."""

import random
import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from core import ui, auth, db

ui.guard("view_dashboard", "Command Center")
user = auth.current_user()

open_case_count = db.query_one("SELECT COUNT(*) c FROM cases WHERE status NOT IN ('RESOLVED','CLOSED')")["c"]
critical_alert_count = db.query_one("SELECT COUNT(*) c FROM alerts WHERE severity = 'CRITICAL'")["c"]
ui.hero_banner(
    eyebrow="AML INTELLIGENCE · COMMAND CENTER",
    title=f"Welcome back, {user['full_name'] or user['username']}",
    subtitle=(f"{auth.ROLE_LABELS.get(user['role'], user['role'])} workspace — "
              f"{critical_alert_count} critical alert(s) and {open_case_count} open case(s) need attention today."),
    image=ui.HERO_IMAGE_DARK,
)

# ---------------------------------------------------------------------------
# KPI row — sourced from the structured investigation dataset (DEMO DATA)
# ---------------------------------------------------------------------------

total_tx = db.query_one("SELECT COUNT(*) c FROM transactions")["c"]
suspicious_tx = db.query_one("SELECT COUNT(*) c FROM transactions WHERE is_flagged = 1")["c"]
suspicious_amt = db.query_one("SELECT COALESCE(SUM(amount),0) s FROM transactions WHERE is_flagged = 1")["s"]
confirmed_fraud = db.query_one("SELECT COUNT(*) c FROM cases WHERE decision = 'Confirmed Fraud'")["c"]
false_positives = db.query_one("SELECT COUNT(*) c FROM cases WHERE decision = 'False Positive'")["c"]
open_alerts = db.query_one("SELECT COUNT(*) c FROM alerts WHERE status NOT IN ('RESOLVED','FALSE POSITIVE')")["c"]
critical_alerts = db.query_one("SELECT COUNT(*) c FROM alerts WHERE severity = 'CRITICAL'")["c"]
open_cases = db.query_one("SELECT COUNT(*) c FROM cases WHERE status NOT IN ('RESOLVED','CLOSED')")["c"]
high_risk_customers = db.query_one("SELECT COUNT(*) c FROM customers WHERE risk_level IN ('HIGH','CRITICAL')")["c"]
high_risk_accounts = db.query_one("SELECT COUNT(*) c FROM accounts WHERE risk_level IN ('HIGH','CRITICAL')")["c"]
detection_rate = (suspicious_tx / total_tx * 100) if total_tx else 0
avg_inv_days_row = db.query_one(
    "SELECT AVG(JULIANDAY(decided_at) - JULIANDAY(created_at)) d FROM cases WHERE decided_at IS NOT NULL"
)
avg_inv_days = avg_inv_days_row["d"] or 0

r1 = st.columns(5)
r1[0].metric("Total Transactions", f"{total_tx:,}")
r1[1].metric("Suspicious Transactions", f"{suspicious_tx:,}", delta_color="inverse")
r1[2].metric("Confirmed Fraud Cases", f"{confirmed_fraud:,}")
r1[3].metric("False Positives", f"{false_positives:,}")
r1[4].metric("Detection Rate", f"{detection_rate:.1f}%")

r2 = st.columns(5)
r2[0].metric("Open Alerts", f"{open_alerts:,}")
r2[1].metric("Critical Alerts", f"{critical_alerts:,}", delta_color="inverse")
r2[2].metric("Open Cases", f"{open_cases:,}")
r2[3].metric("High-Risk Customers", f"{high_risk_customers:,}")
r2[4].metric("Avg. Investigation Time", f"{avg_inv_days:.1f} days")

st.markdown("<br>", unsafe_allow_html=True)

colors = ui.plot_colors()
chart_template = "plotly_dark" if st.session_state.theme == "dark" else "plotly_white"

c1, c2 = st.columns(2)
with c1:
    st.markdown('<p class="section-title">Alert Severity Distribution</p>', unsafe_allow_html=True)
    sev_rows = db.query("SELECT severity, COUNT(*) c FROM alerts GROUP BY severity")
    if sev_rows:
        sdf = pd.DataFrame([dict(r) for r in sev_rows])
        fig = px.pie(sdf, names="severity", values="c", hole=0.55, template=chart_template,
                     color="severity",
                     color_discrete_map={"CRITICAL": colors["danger"], "HIGH": colors["warning"],
                                          "MEDIUM": colors["secondary"], "LOW": colors["safe"]})
        fig.update_layout(paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)", height=300, margin=dict(t=10, b=10))
        st.plotly_chart(fig, use_container_width=True)
    else:
        ui.empty_state("No alerts generated yet.")

with c2:
    st.markdown('<p class="section-title">Case Status Distribution</p>', unsafe_allow_html=True)
    case_rows = db.query("SELECT status, COUNT(*) c FROM cases GROUP BY status")
    if case_rows:
        cdf = pd.DataFrame([dict(r) for r in case_rows])
        fig2 = px.bar(cdf, x="status", y="c", template=chart_template, color="status",
                      color_discrete_sequence=[colors["primary"], colors["secondary"], colors["tertiary"],
                                                colors["warning"], colors["danger"], colors["safe"]])
        fig2.update_layout(paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)", height=300,
                            margin=dict(t=10, b=10), showlegend=False)
        st.plotly_chart(fig2, use_container_width=True)
    else:
        ui.empty_state("No cases opened yet.")

c3, c4 = st.columns(2)
with c3:
    st.markdown('<p class="section-title">Risk Distribution — Accounts</p>', unsafe_allow_html=True)
    risk_rows = db.query("SELECT risk_level, COUNT(*) c FROM accounts GROUP BY risk_level")
    if risk_rows:
        rdf = pd.DataFrame([dict(r) for r in risk_rows])
        order = ["LOW", "MEDIUM", "HIGH", "CRITICAL"]
        rdf["risk_level"] = pd.Categorical(rdf["risk_level"], categories=order, ordered=True)
        rdf = rdf.sort_values("risk_level")
        fig3 = px.bar(rdf, x="risk_level", y="c", template=chart_template, color="risk_level",
                      color_discrete_map={"LOW": colors["safe"], "MEDIUM": colors["secondary"],
                                          "HIGH": colors["warning"], "CRITICAL": colors["danger"]})
        fig3.update_layout(paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)", height=300,
                            margin=dict(t=10, b=10), showlegend=False)
        st.plotly_chart(fig3, use_container_width=True)
    else:
        ui.empty_state("No account risk data yet.")

with c4:
    st.markdown('<p class="section-title">Suspicious Activity by Scenario</p>', unsafe_allow_html=True)
    scen_rows = db.query("SELECT scenario, COUNT(*) c FROM transactions WHERE scenario IS NOT NULL GROUP BY scenario ORDER BY c DESC")
    if scen_rows:
        scdf = pd.DataFrame([dict(r) for r in scen_rows])
        fig4 = px.bar(scdf, y="scenario", x="c", orientation="h", template=chart_template,
                      color_discrete_sequence=[colors["primary"]])
        fig4.update_layout(yaxis={"categoryorder": "total ascending"}, paper_bgcolor="rgba(0,0,0,0)",
                            plot_bgcolor="rgba(0,0,0,0)", height=300, margin=dict(t=10, b=10))
        st.plotly_chart(fig4, use_container_width=True)
    else:
        ui.empty_state("No flagged scenarios yet.")

st.markdown('<p class="section-title">Transaction Volume Over Time</p>', unsafe_allow_html=True)
vol_rows = db.query("SELECT ts, amount, is_flagged FROM transactions")
if vol_rows:
    vdf = pd.DataFrame([dict(r) for r in vol_rows])
    vdf["date"] = pd.to_datetime(vdf["ts"], errors="coerce").dt.date
    daily = vdf.groupby(["date", "is_flagged"])["amount"].sum().reset_index()
    daily["Type"] = daily["is_flagged"].map({0: "Normal", 1: "Suspicious"})
    fig5 = px.area(daily, x="date", y="amount", color="Type", template=chart_template,
                    color_discrete_map={"Normal": colors["secondary"], "Suspicious": colors["danger"]})
    fig5.update_layout(paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)", height=260,
                        margin=dict(t=10, b=10), legend=dict(orientation="h", y=1.15))
    st.plotly_chart(fig5, use_container_width=True)

st.markdown("---")

# ---------------------------------------------------------------------------
# Preserved legacy analytics: bulk PaySim-scale transaction monitoring
# ---------------------------------------------------------------------------

with st.expander("Bulk Transaction Monitoring — PaySim-scale Analytics (legacy module)", expanded=False):
    st.caption("Preserved from the original build: aggregate analytics over a large synthetic/PaySim transaction "
               "sample, independent of the structured investigation dataset above.")

    # Streamlit executes everything inside an expander on every rerun
    # regardless of whether it's visually open — this block generates/loads
    # up to 100,000 rows and builds two charts, so it's opt-in rather than
    # eager: most Command Center visits never touch this legacy module, and
    # running it unconditionally on every navigation was the single biggest
    # avoidable cost on this page.
    if not st.session_state.get("show_legacy_paysim"):
        if st.button("Load legacy PaySim analytics", key="load_legacy_paysim"):
            st.session_state["show_legacy_paysim"] = True
            st.rerun()
    else:
        @st.cache_data
        def make_synthetic(n=15000):
            np.random.seed(42)
            types = ["CASH_OUT", "PAYMENT", "CASH_IN", "TRANSFER", "DEBIT"]
            weights = [0.35, 0.34, 0.22, 0.08, 0.01]
            tx_types = np.random.choice(types, n, p=weights)
            amounts = np.random.exponential(150000, n).clip(1, 10_000_000)
            is_fraud = np.zeros(n, dtype=int)
            fraud_idx = np.where((tx_types == "TRANSFER") | (tx_types == "CASH_OUT"))[0]
            chosen = np.random.choice(fraud_idx, size=max(1, int(len(fraud_idx) * 0.013)), replace=False)
            is_fraud[chosen] = 1
            amounts[chosen] = np.random.uniform(200000, 9000000, len(chosen))
            return pd.DataFrame({
                "step": np.random.randint(1, 744, n), "type": tx_types, "amount": amounts.round(2),
                "sender": [f"C{random.randint(1000000, 9999999)}" for _ in range(n)],
                "receiver": [f"{'M' if random.random() < 0.5 else 'C'}{random.randint(1000000, 9999999)}" for _ in range(n)],
                "isfraud": is_fraud, "isflaggedfraud": ((amounts > 200000).astype(int) & is_fraud),
            })

        @st.cache_data
        def load_data(path, n):
            try:
                df = pd.read_csv(path, nrows=n)
                df.columns = [c.lower() for c in df.columns]
                df.rename(columns={"nameorig": "sender", "namedest": "receiver"}, inplace=True)
                if "isfraud" not in df.columns:
                    df["isfraud"] = 0
                if "isflaggedfraud" not in df.columns:
                    df["isflaggedfraud"] = 0
                return df, True
            except Exception:
                return make_synthetic(n), False

        csv_file = st.text_input("PaySim CSV filename", value="PS_20174392719_1491204439457_log.csv")
        sample_n = st.slider("Rows to load", 5000, 100000, 15000, step=5000)
        bdf, loaded_real = load_data(csv_file, sample_n)
        st.caption(f"{'Loaded real PaySim CSV' if loaded_real else 'CSV not found — using synthetic sample'} — {len(bdf):,} rows")

        bc1, bc2 = st.columns(2)
        with bc1:
            sb_df = bdf.groupby(["type", "isfraud"]).size().reset_index(name="count")
            sb_df["label"] = sb_df["isfraud"].map({0: "Clean", 1: "Fraud"})
            fig = px.sunburst(sb_df, path=["type", "label"], values="count", color="label",
                               color_discrete_map={"Clean": colors["safe"], "Fraud": colors["danger"]}, template=chart_template)
            fig.update_layout(paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)", margin=dict(t=10, b=10), height=300)
            st.plotly_chart(fig, use_container_width=True)
        with bc2:
            gdf = bdf.groupby("type")["amount"].sum().reset_index()
            fig2 = px.bar(gdf, x="type", y="amount", template=chart_template, color="type",
                          color_discrete_sequence=list(colors.values()))
            fig2.update_layout(paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)", margin=dict(t=10, b=10), height=300, showlegend=False)
            st.plotly_chart(fig2, use_container_width=True)
