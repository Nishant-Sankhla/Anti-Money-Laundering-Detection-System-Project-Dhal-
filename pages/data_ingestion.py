"""Data Ingestion — validated CSV/Excel import of new transaction records.
Never silently corrupts or discards data: every rejected row is reported
with a reason, valid rows are inserted, duplicates are reported separately."""

import io
import pandas as pd
import streamlit as st

from core import ui, auth, db
from core.audit import log_action

ui.guard("import_data", "Data Ingestion")
ui.page_header("Data Ingestion", "Import new transaction records from CSV or Excel with full validation.")

user = auth.current_user()
REQUIRED_COLS = ["sender", "receiver", "amount", "ts"]
OPTIONAL_COLS = ["tx_id", "tx_type", "currency", "channel", "location"]

st.markdown('<p class="section-title">Expected Format</p>', unsafe_allow_html=True)
st.caption("Required columns: sender, receiver, amount, ts (ISO timestamp). "
          "Optional: tx_id, tx_type, currency, channel, location.")
template = pd.DataFrame([{
    "tx_id": "", "sender": "ACC-100001", "receiver": "ACC-100002", "amount": 15000,
    "tx_type": "TRANSFER", "ts": "2026-01-01T10:00:00", "currency": "USD", "channel": "Wire", "location": "US",
}])
st.download_button(":material/download: Download CSV Template", template.to_csv(index=False).encode("utf-8"),
                   "transaction_import_template.csv", "text/csv")

uploaded = st.file_uploader("Upload transactions (CSV or Excel)", type=["csv", "xlsx"])

if uploaded is not None:
    try:
        if uploaded.name.endswith(".xlsx"):
            raw = pd.read_excel(uploaded)
        else:
            raw = pd.read_csv(uploaded)
    except Exception as e:
        st.error(f"Could not read the file: {e}")
        st.stop()

    raw.columns = [c.strip().lower() for c in raw.columns]
    missing_required = [c for c in REQUIRED_COLS if c not in raw.columns]
    if missing_required:
        st.error(f"File is missing required column(s): {', '.join(missing_required)}. Import aborted — no data was changed.")
        st.stop()

    received = len(raw)
    valid_rows, rejected_rows, duplicate_rows, warnings = [], [], [], []
    existing_tx_ids = {r["tx_id"] for r in db.query("SELECT tx_id FROM transactions")}
    seen_in_file = set()
    next_seq = db.query_one("SELECT COUNT(*) c FROM transactions")["c"]

    for idx, row in raw.iterrows():
        reasons = []
        sender = str(row.get("sender", "")).strip()
        receiver = str(row.get("receiver", "")).strip()
        amount = row.get("amount")
        ts_raw = row.get("ts")

        if not sender or sender.lower() == "nan":
            reasons.append("missing sender")
        if not receiver or receiver.lower() == "nan":
            reasons.append("missing receiver")
        try:
            amount = float(amount)
            if amount <= 0:
                reasons.append("amount must be positive")
        except (TypeError, ValueError):
            reasons.append("invalid amount")
            amount = None
        ts_parsed = pd.to_datetime(ts_raw, errors="coerce")
        if pd.isna(ts_parsed):
            reasons.append("invalid/unparseable timestamp")

        if reasons:
            rejected_rows.append({"row": idx + 2, "sender": sender, "receiver": receiver, "amount": row.get("amount"),
                                  "ts": ts_raw, "reason": "; ".join(reasons)})
            continue

        tx_id = str(row.get("tx_id") or "").strip()
        dedup_key = tx_id if tx_id else f"{sender}|{receiver}|{amount}|{ts_parsed.isoformat()}"
        if (tx_id and tx_id in existing_tx_ids) or dedup_key in seen_in_file:
            duplicate_rows.append({"row": idx + 2, "tx_id": tx_id or "(generated)", "sender": sender, "receiver": receiver, "amount": amount})
            continue
        seen_in_file.add(dedup_key)

        if not tx_id:
            next_seq += 1
            tx_id = f"TXN-{100000 + next_seq}"
            warnings.append(f"Row {idx + 2}: no tx_id provided — generated {tx_id}.")

        valid_rows.append({
            "tx_id": tx_id, "sender": sender, "receiver": receiver, "amount": amount,
            "currency": str(row.get("currency") or "USD"), "tx_type": str(row.get("tx_type") or "TRANSFER"),
            "channel": str(row.get("channel") or "Import"), "location": str(row.get("location") or ""),
            "ts": ts_parsed.isoformat(), "is_fraud": 0, "is_flagged": 0, "risk_score": 0, "scenario": None,
        })

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Records Received", received)
    m2.metric("Valid", len(valid_rows))
    m3.metric("Rejected", len(rejected_rows))
    m4.metric("Duplicates", len(duplicate_rows))

    if rejected_rows:
        with st.expander(f":material/error: Rejected Rows ({len(rejected_rows)})"):
            st.dataframe(pd.DataFrame(rejected_rows), use_container_width=True, hide_index=True)
    if duplicate_rows:
        with st.expander(f":material/content_copy: Duplicate Rows ({len(duplicate_rows)})"):
            st.dataframe(pd.DataFrame(duplicate_rows), use_container_width=True, hide_index=True)
    if warnings:
        with st.expander(f":material/warning: Warnings ({len(warnings)})"):
            for w in warnings:
                st.caption(w)

    if valid_rows:
        st.markdown('<p class="section-title">Preview — Valid Records</p>', unsafe_allow_html=True)
        st.dataframe(pd.DataFrame(valid_rows), use_container_width=True, hide_index=True)

        if st.button(f":material/upload: Import {len(valid_rows)} Valid Records", type="primary"):
            for r in valid_rows:
                db.execute(
                    """INSERT INTO transactions (tx_id, sender, receiver, amount, currency, tx_type, channel, location, ts, is_fraud, is_flagged, risk_score, scenario)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (r["tx_id"], r["sender"], r["receiver"], r["amount"], r["currency"], r["tx_type"], r["channel"],
                     r["location"], r["ts"], r["is_fraud"], r["is_flagged"], r["risk_score"], r["scenario"]),
                )
            log_action(user["username"], "DATA_IMPORTED", "transactions", f"{len(valid_rows)} rows",
                       None, f"received={received}, rejected={len(rejected_rows)}, duplicates={len(duplicate_rows)}")
            from core import demo_data
            demo_data.sync_neo4j(best_effort=True)
            st.cache_resource.clear()
            st.success(f"Imported {len(valid_rows)} transactions. Recompute risk scores from Detection Engine to reflect the new data.")
