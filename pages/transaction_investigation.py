"""Transaction Intelligence — filterable transaction ledger with a detailed
per-transaction investigation view (risk factors, related accounts, network)."""

import pandas as pd
import streamlit as st

from core import ui, db, profile
from core import network_intel as ni

ui.guard("investigate", "Transaction Intelligence")
ui.page_header("Transaction Intelligence", "Investigate individual transactions and surrounding context.")

all_tx, G, pagerank, model = ui.get_engine_context()

if all_tx.empty:
    ui.empty_state("No transactions in the system yet.")
    st.stop()

with st.expander(":material/filter_alt: Filters", expanded=True):
    fc1, fc2, fc3, fc4 = st.columns(4)
    with fc1:
        types = sorted(all_tx["tx_type"].dropna().unique().tolist())
        type_sel = st.multiselect("Transaction type", types, default=types)
    with fc2:
        min_amt = st.number_input("Minimum amount", value=0, step=1000)
    with fc3:
        flagged_only = st.checkbox("Flagged / suspicious only", value=False)
    with fc4:
        search_id = st.text_input("Search by Transaction / Account ID")

fdf = all_tx.copy()
if type_sel:
    fdf = fdf[fdf["tx_type"].isin(type_sel)]
if min_amt:
    fdf = fdf[fdf["amount"] >= min_amt]
if flagged_only:
    fdf = fdf[fdf["is_flagged"] == 1]
if search_id:
    s = search_id.strip().upper()
    fdf = fdf[fdf["tx_id"].str.upper().str.contains(s) | fdf["sender"].str.upper().str.contains(s) | fdf["receiver"].str.upper().str.contains(s)]

st.caption(f"{len(fdf):,} transactions match current filters")
display_cols = ["tx_id", "ts", "sender", "receiver", "amount", "tx_type", "channel", "location", "is_flagged", "scenario"]
st.dataframe(fdf[display_cols].sort_values("ts", ascending=False).head(500), use_container_width=True, hide_index=True)

st.markdown("---")
st.markdown('<p class="section-title">Transaction Detail</p>', unsafe_allow_html=True)

tx_ids = fdf["tx_id"].tolist()
if not tx_ids:
    ui.empty_state("No transactions match the current filters.")
    st.stop()

selected_tx = st.selectbox("Select a transaction to investigate", tx_ids)
tx = db.query_one("SELECT * FROM transactions WHERE tx_id = ?", (selected_tx,))

d1, d2, d3 = st.columns(3)
with d1:
    st.markdown('<div class="aml-card"><p class="section-title">Transaction</p>'
                f'<div class="aml-kv"><span class="k">ID</span><span class="v">{tx["tx_id"]}</span></div>'
                f'<div class="aml-kv"><span class="k">Timestamp</span><span class="v">{ui.fmt_dt(tx["ts"])}</span></div>'
                f'<div class="aml-kv"><span class="k">Type</span><span class="v">{tx["tx_type"]}</span></div>'
                f'<div class="aml-kv"><span class="k">Channel</span><span class="v">{tx["channel"]}</span></div>'
                f'<div class="aml-kv"><span class="k">Location</span><span class="v">{tx["location"]}</span></div>'
                f'<div class="aml-kv"><span class="k">Amount</span><span class="v">{ui.fmt_money(tx["amount"])}</span></div>'
                '</div>', unsafe_allow_html=True)

sender_acc = profile.get_account(tx["sender"])
receiver_acc = profile.get_account(tx["receiver"])
with d2:
    s_risk = f"{sender_acc['risk_score']:.0f} ({sender_acc['risk_level']})" if sender_acc else "Unknown / external"
    st.markdown('<div class="aml-card"><p class="section-title">Sender</p>'
                f'<div class="aml-kv"><span class="k">Account</span><span class="v">{tx["sender"]}</span></div>'
                f'<div class="aml-kv"><span class="k">Risk</span><span class="v">{s_risk}</span></div>'
                '</div>', unsafe_allow_html=True)
with d3:
    r_risk = f"{receiver_acc['risk_score']:.0f} ({receiver_acc['risk_level']})" if receiver_acc else "Unknown / external"
    st.markdown('<div class="aml-card"><p class="section-title">Receiver</p>'
                f'<div class="aml-kv"><span class="k">Account</span><span class="v">{tx["receiver"]}</span></div>'
                f'<div class="aml-kv"><span class="k">Risk</span><span class="v">{r_risk}</span></div>'
                '</div>', unsafe_allow_html=True)

st.markdown('<p class="section-title">Risk Factors</p>', unsafe_allow_html=True)
factors = []
if tx["is_flagged"]:
    factors.append(f"Flagged during generation as part of scenario: **{tx['scenario']}**." if tx["scenario"] else "Flagged as suspicious.")
if tx["amount"] >= 500000:
    factors.append("High-value transaction (≥ $500,000).")
if sender_acc and sender_acc["risk_level"] in ("HIGH", "CRITICAL"):
    factors.append(f"Sender account is {sender_acc['risk_level']} risk.")
if receiver_acc and receiver_acc["risk_level"] in ("HIGH", "CRITICAL"):
    factors.append(f"Receiver account is {receiver_acc['risk_level']} risk.")
cycles = ni.detect_cycles(G)
in_cycle_nodes = ni.nodes_in_cycles(cycles)
if tx["sender"] in in_cycle_nodes and tx["receiver"] in in_cycle_nodes:
    factors.append("Both accounts sit on a detected circular fund-flow path.")
if not factors:
    factors.append("No elevated risk factors identified for this transaction.")
for f in factors:
    st.markdown(f'<div class="reason-chip">{f}</div>', unsafe_allow_html=True)

sc1, sc2 = st.columns(2)
with sc1:
    st.markdown('<p class="section-title">Related Accounts (network neighbors)</p>', unsafe_allow_html=True)
    rel = ni.related_entities(G, tx["sender"])
    st.write("Sender's counterparties:", ", ".join((rel["senders_to_me"] + rel["receivers_from_me"])[:15]) or "None")

with sc2:
    st.markdown('<p class="section-title">Similar Transactions</p>', unsafe_allow_html=True)
    similar = all_tx[(all_tx["tx_type"] == tx["tx_type"]) &
                      (all_tx["amount"].between(tx["amount"] * 0.85, tx["amount"] * 1.15)) &
                      (all_tx["tx_id"] != tx["tx_id"])]
    st.dataframe(similar[["tx_id", "sender", "receiver", "amount", "ts"]].head(10), use_container_width=True, hide_index=True)
