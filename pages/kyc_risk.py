"""KYC & Risk Profile — portfolio-wide compliance view across all customers:
KYC status, risk categorization and risk trend. Drill into any customer via
Customer & Account 360 for the full investigation detail."""

import pandas as pd
import plotly.express as px
import streamlit as st

from core import ui, db

ui.guard("investigate", "KYC & Risk Profile")
ui.page_header("KYC & Risk Profile", "Portfolio-wide Know Your Customer status and risk categorization.")

customers = db.query("SELECT * FROM customers")
if not customers:
    ui.empty_state("No customers on record.")
    st.stop()

cdf = pd.DataFrame([dict(c) for c in customers])
acct_counts = pd.DataFrame([dict(r) for r in db.query("SELECT customer_id, COUNT(*) n_accounts FROM accounts GROUP BY customer_id")])
alert_counts = pd.DataFrame([dict(r) for r in db.query("SELECT customer_id, COUNT(*) n_alerts FROM alerts GROUP BY customer_id")])
case_counts = pd.DataFrame([dict(r) for r in db.query("SELECT customer_id, COUNT(*) n_cases FROM cases GROUP BY customer_id")])

for extra in (acct_counts, alert_counts, case_counts):
    if not extra.empty:
        cdf = cdf.merge(extra, on="customer_id", how="left")
for col in ("n_accounts", "n_alerts", "n_cases"):
    if col in cdf.columns:
        cdf[col] = cdf[col].fillna(0).astype(int)
    else:
        cdf[col] = 0

f1, f2, f3, f4 = st.columns(4)
with f1:
    kyc_filter = st.multiselect("KYC status", sorted(cdf["kyc_status"].unique()), default=list(cdf["kyc_status"].unique()))
with f2:
    risk_filter = st.multiselect("Risk level", ["LOW", "MEDIUM", "HIGH", "CRITICAL"], default=["LOW", "MEDIUM", "HIGH", "CRITICAL"])
with f3:
    segment_filter = st.multiselect("Segment", sorted(cdf["segment"].dropna().unique()), default=list(cdf["segment"].dropna().unique()))
with f4:
    country_filter = st.multiselect("Country", sorted(cdf["country"].dropna().unique()), default=list(cdf["country"].dropna().unique()))

view = cdf[cdf["kyc_status"].isin(kyc_filter) & cdf["risk_level"].isin(risk_filter) &
           cdf["segment"].isin(segment_filter) & cdf["country"].isin(country_filter)]

m1, m2, m3, m4 = st.columns(4)
m1.metric("Customers", len(view))
m2.metric("High/Critical Risk", int((view["risk_level"].isin(["HIGH", "CRITICAL"])).sum()))
m3.metric("KYC Failed/Pending", int((view["kyc_status"] != "VERIFIED").sum()))
m4.metric("Avg. Risk Score", f"{view['risk_score'].mean():.0f}" if len(view) else "0")

colors = ui.plot_colors()
chart_template = "plotly_dark" if st.session_state.theme == "dark" else "plotly_white"
cc1, cc2 = st.columns(2)
with cc1:
    st.markdown('<p class="section-title">Risk Level Distribution</p>', unsafe_allow_html=True)
    rl = view.groupby("risk_level").size().reset_index(name="count")
    fig = px.bar(rl, x="risk_level", y="count", template=chart_template, color="risk_level",
                 color_discrete_map={"LOW": colors["safe"], "MEDIUM": colors["secondary"],
                                      "HIGH": colors["warning"], "CRITICAL": colors["danger"]})
    fig.update_layout(paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)", height=280, showlegend=False)
    st.plotly_chart(fig, use_container_width=True)
with cc2:
    st.markdown('<p class="section-title">KYC Status</p>', unsafe_allow_html=True)
    ks = view.groupby("kyc_status").size().reset_index(name="count")
    fig2 = px.pie(ks, names="kyc_status", values="count", hole=0.5, template=chart_template)
    fig2.update_layout(paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)", height=280)
    st.plotly_chart(fig2, use_container_width=True)

st.markdown('<p class="section-title">Customer Risk Register</p>', unsafe_allow_html=True)
show_cols = ["customer_id", "full_name", "kyc_status", "risk_level", "risk_score", "prev_risk_score",
             "segment", "country", "n_accounts", "n_alerts", "n_cases"]
st.dataframe(view[show_cols].sort_values("risk_score", ascending=False), use_container_width=True, hide_index=True)

st.markdown("---")
pick = st.selectbox("Open in Customer & Account 360", ["Select..."] + view["customer_id"].tolist())
if pick != "Select...":
    st.session_state["kyc_selected_customer"] = pick
    st.switch_page("pages/customer_360.py")
