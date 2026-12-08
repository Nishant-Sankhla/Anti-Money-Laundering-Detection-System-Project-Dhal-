"""Customer 360 / Account 360 — a single, complete view of a customer's
identity, accounts, financial activity, risk trend and investigation history."""

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from core import ui, db, profile

ui.guard("investigate", "Customer & Account 360")
ui.page_header("Customer & Account 360", "Complete identity, financial activity and risk view for one customer.")

all_tx, G, pagerank, model = ui.get_engine_context()

customers = db.query("SELECT customer_id, full_name, risk_score FROM customers ORDER BY risk_score DESC")
if not customers:
    ui.empty_state("No customers in the system yet.")
    st.stop()

options = {f"{c['customer_id']} — {c['full_name']} (risk {c['risk_score']:.0f})": c["customer_id"] for c in customers}
preselect = st.session_state.pop("kyc_selected_customer", None)
labels = list(options.keys())
default_idx = 0
if preselect:
    for i, lbl in enumerate(labels):
        if options[lbl] == preselect:
            default_idx = i
            break
choice = st.selectbox("Select customer", labels, index=default_idx)
customer_id = options[choice]

cust = profile.get_customer(customer_id)
accounts = profile.accounts_for_customer(customer_id)

st.markdown("### Identity")
i1, i2, i3, i4 = st.columns(4)
i1.metric("Customer ID", cust["customer_id"])
i2.metric("KYC Status", cust["kyc_status"])
i3.metric("Segment", cust["segment"] or "—")
i4.metric("Country", cust["country"] or "—")

st.markdown(f"**{cust['full_name']}** &nbsp; {ui.risk_badge(cust['risk_level'])}", unsafe_allow_html=True)
st.caption(f"Onboarded {ui.fmt_dt(cust['onboarded_at'])} · Customer risk trend: "
           f"{cust['prev_risk_score']:.0f} → {cust['risk_score']:.0f}")

st.markdown("---")
st.markdown("### Accounts")

if not accounts:
    ui.empty_state("This customer has no accounts on record.")
    st.stop()

profiles = [profile.account_profile(a["account_id"], all_tx, G, pagerank, model) for a in accounts]
profiles = [p for p in profiles if p]

total_inflow = sum(p["tx_df"][p["tx_df"]["receiver"] == p["account"]["account_id"]]["amount"].sum() for p in profiles)
total_outflow = sum(p["tx_df"][p["tx_df"]["sender"] == p["account"]["account_id"]]["amount"].sum() for p in profiles)
total_suspicious = sum(p["summary"]["suspicious_amount"] for p in profiles)

f1, f2, f3, f4 = st.columns(4)
f1.metric("Total Inflow", ui.fmt_money(total_inflow))
f2.metric("Total Outflow", ui.fmt_money(total_outflow))
f3.metric("Suspicious Amount", ui.fmt_money(total_suspicious))
f4.metric("Accounts", len(accounts))

for p in profiles:
    acc, risk, summ, net = p["account"], p["risk"], p["summary"], p["network"]
    with st.expander(f"{acc['account_id']} · {acc['account_type']} · {acc['status']} — risk {risk['total_score']:.0f} ({risk['level']})"):
        a1, a2, a3 = st.columns(3)
        with a1:
            st.markdown('<p class="section-title">Financial Activity</p>', unsafe_allow_html=True)
            st.write(f"Transactions: **{summ['total_tx']}**")
            st.write(f"Total value: **{ui.fmt_money(summ['total_value'])}**")
            st.write(f"Suspicious: **{summ['suspicious_count']}** ({ui.fmt_money(summ['suspicious_amount'])})")
        with a2:
            st.markdown('<p class="section-title">Risk</p>', unsafe_allow_html=True)
            st.markdown(ui.risk_badge(risk["level"]), unsafe_allow_html=True)
            st.write(f"Score: **{risk['total_score']:.0f}**")
            for reason in risk["reasons"][:4]:
                st.markdown(f'<div class="reason-chip">{reason}</div>', unsafe_allow_html=True)
        with a3:
            st.markdown('<p class="section-title">Relationships</p>', unsafe_allow_html=True)
            st.write(f"Connected accounts: **{net['neighbors']}**")
            st.write(f"Circular flow: **{'Yes' if net['in_cycle'] else 'No'}**")
            st.write(", ".join((net["related_senders"] + net["related_receivers"])[:10]) or "None")

        st.markdown('<p class="section-title">Investigation History</p>', unsafe_allow_html=True)
        if not p["alerts"] and not p["cases"]:
            st.caption("No prior alerts or cases.")
        for al in p["alerts"][:5]:
            st.markdown(f'{ui.status_badge(al["status"])} {al["alert_id"]} — {al["alert_type"]}', unsafe_allow_html=True)
        for cs in p["cases"][:5]:
            st.markdown(f'{ui.status_badge(cs["status"])} {cs["case_id"]} — {cs["title"]}'
                        + (f" — decision: {cs['decision']}" if cs["decision"] else ""), unsafe_allow_html=True)

        if not p["tx_df"].empty:
            st.dataframe(p["tx_df"].sort_values("ts", ascending=False).head(25), use_container_width=True, hide_index=True)

        ui.render_neo4j_account_panel(acc["account_id"])
