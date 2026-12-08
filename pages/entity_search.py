"""Central Investigation Search — look up any Customer / Account / Transaction
/ Alert / Case ID and land on a full Entity Investigation Profile."""

import streamlit as st

from core import ui, auth, db, profile

ui.guard("investigate", "Entity Search")
ui.page_header("Entity Investigation Search", "Search by Customer ID, Account ID, Transaction ID, Alert ID or Case ID.")

all_tx, G, pagerank, model = ui.get_engine_context()

example_accounts = db.query("SELECT account_id FROM accounts ORDER BY risk_score DESC LIMIT 5")
example_hint = ", ".join(r["account_id"] for r in example_accounts) if example_accounts else "ACC-100001"

prefill_query = st.session_state.pop("entity_search_prefill", "")

c1, c2 = st.columns([3, 1])
with c1:
    query = st.text_input("Search", value=prefill_query, placeholder=f"e.g. {example_hint}  ·  or a customer name", label_visibility="collapsed")
with c2:
    search_btn = st.button(":material/search: Investigate", type="primary", use_container_width=True)

if not query:
    ui.empty_state("Enter a Customer, Account, Transaction, Alert or Case ID to begin.", ":material/travel_explore:")
    st.stop()

etype, eid = profile.resolve_query(query)

if etype is None:
    st.warning(f"No matching entity found for “{query}”.")
    st.stop()

# Normalize everything down to an account-centric profile — the platform's
# canonical Entity Investigation Profile.
account_id = None
if etype == "account":
    account_id = eid
elif etype == "customer":
    accts = profile.accounts_for_customer(eid)
    account_id = accts[0]["account_id"] if accts else None
elif etype == "transaction":
    tx = db.query_one("SELECT * FROM transactions WHERE tx_id = ?", (eid,))
    account_id = tx["sender"] if tx else None
elif etype == "alert":
    alert = db.query_one("SELECT * FROM alerts WHERE alert_id = ?", (eid,))
    account_id = alert["account_id"] if alert else None
elif etype == "case":
    case = db.query_one("SELECT * FROM cases WHERE case_id = ?", (eid,))
    account_id = case["account_id"] if case else None

if not account_id:
    st.warning("Matched an entity, but it has no associated account to profile.")
    st.stop()

prof = profile.account_profile(account_id, all_tx, G, pagerank, model)
if not prof:
    st.error("Could not build a profile for this account.")
    st.stop()

acc, cust, summ, risk, net = prof["account"], prof["customer"], prof["summary"], prof["risk"], prof["network"]

st.success(f"Matched **{etype.title()}** “{query}” → Account **{account_id}**")
st.markdown(f"### {account_id} {ui.risk_badge(risk['level'])}", unsafe_allow_html=True)

top = st.columns(4)
with top[0]:
    st.markdown('<div class="aml-card"><p class="section-title">Account Profile</p>'
                f'<div class="aml-kv"><span class="k">Customer</span><span class="v">{cust["full_name"] if cust else "—"}</span></div>'
                f'<div class="aml-kv"><span class="k">Account Type</span><span class="v">{acc["account_type"]}</span></div>'
                f'<div class="aml-kv"><span class="k">Status</span><span class="v">{acc["status"]}</span></div>'
                f'<div class="aml-kv"><span class="k">KYC Status</span><span class="v">{cust["kyc_status"] if cust else "—"}</span></div>'
                f'<div class="aml-kv"><span class="k">Opened</span><span class="v">{acc["opened_date"]}</span></div>'
                '</div>', unsafe_allow_html=True)
with top[1]:
    st.markdown('<div class="aml-card"><p class="section-title">Transaction Summary</p>'
                f'<div class="aml-kv"><span class="k">Total Transactions</span><span class="v">{summ["total_tx"]}</span></div>'
                f'<div class="aml-kv"><span class="k">Incoming / Outgoing</span><span class="v">{summ["incoming"]} / {summ["outgoing"]}</span></div>'
                f'<div class="aml-kv"><span class="k">Total Value</span><span class="v">{ui.fmt_money(summ["total_value"])}</span></div>'
                f'<div class="aml-kv"><span class="k">Suspicious Tx</span><span class="v">{summ["suspicious_count"]}</span></div>'
                f'<div class="aml-kv"><span class="k">Suspicious Amount</span><span class="v">{ui.fmt_money(summ["suspicious_amount"])}</span></div>'
                '</div>', unsafe_allow_html=True)
with top[2]:
    st.markdown('<div class="aml-card"><p class="section-title">Risk</p>'
                f'<div class="aml-kv"><span class="k">Risk Score</span><span class="v">{risk["total_score"]:.0f} / 100</span></div>'
                f'<div class="aml-kv"><span class="k">Risk Level</span><span class="v">{risk["level"]}</span></div>'
                f'<div class="aml-kv"><span class="k">Rule Score</span><span class="v">{risk["components"]["rule"]:.0f}</span></div>'
                f'<div class="aml-kv"><span class="k">Behavioral</span><span class="v">{risk["components"]["behavioral"]:.0f}</span></div>'
                f'<div class="aml-kv"><span class="k">ML Anomaly</span><span class="v">{risk["components"]["ml"]:.0f}</span></div>'
                f'<div class="aml-kv"><span class="k">Network</span><span class="v">{risk["components"]["network"]:.0f}</span></div>'
                '</div>', unsafe_allow_html=True)
with top[3]:
    st.markdown('<div class="aml-card"><p class="section-title">Network Position</p>'
                f'<div class="aml-kv"><span class="k">Connected Accounts</span><span class="v">{net["neighbors"]}</span></div>'
                f'<div class="aml-kv"><span class="k">Incoming Links</span><span class="v">{net["in_degree"]}</span></div>'
                f'<div class="aml-kv"><span class="k">Outgoing Links</span><span class="v">{net["out_degree"]}</span></div>'
                f'<div class="aml-kv"><span class="k">Circular Flow</span><span class="v">{"YES" if net["in_cycle"] else "No"}</span></div>'
                '</div>', unsafe_allow_html=True)

st.markdown('<p class="section-title">Risk Indicators</p>', unsafe_allow_html=True)
for reason in risk["reasons"]:
    st.markdown(f'<div class="reason-chip">{reason}</div>', unsafe_allow_html=True)

rc1, rc2 = st.columns(2)
with rc1:
    st.markdown('<p class="section-title">Related Entities</p>', unsafe_allow_html=True)
    st.caption("Accounts that sent funds to this account:")
    st.write(", ".join(net["related_senders"][:20]) or "None")
    st.caption("Accounts that received funds from this account:")
    st.write(", ".join(net["related_receivers"][:20]) or "None")

with rc2:
    st.markdown('<p class="section-title">Case History</p>', unsafe_allow_html=True)
    if not prof["alerts"] and not prof["cases"]:
        ui.empty_state("No prior alerts or cases for this account.")
    for a in prof["alerts"][:5]:
        st.markdown(f'{ui.status_badge(a["status"])} **{a["alert_id"]}** — {a["alert_type"]} '
                    f'({ui.fmt_dt(a["created_at"])})', unsafe_allow_html=True)
    for c in prof["cases"][:5]:
        st.markdown(f'{ui.status_badge(c["status"])} **{c["case_id"]}** — {c["title"]} '
                    f'({ui.fmt_dt(c["created_at"])})', unsafe_allow_html=True)

st.markdown("<br>", unsafe_allow_html=True)
ui.render_neo4j_account_panel(account_id)

st.markdown("<br>", unsafe_allow_html=True)
if not prof["tx_df"].empty:
    with st.expander(f":material/receipt_long: Transaction History ({len(prof['tx_df'])})", expanded=False):
        st.dataframe(prof["tx_df"].sort_values("ts", ascending=False), use_container_width=True, hide_index=True)

if auth.has_permission(auth.current_role(), "create_case"):
    if st.button(":material/work: Start Investigation / Create Case", type="primary"):
        st.session_state["prefill_case"] = {
            "account_id": account_id, "customer_id": acc["customer_id"],
            "risk_score": risk["total_score"], "priority": risk["level"],
            "title": f"Investigation — {account_id}",
        }
        st.switch_page("pages/case_management.py")
