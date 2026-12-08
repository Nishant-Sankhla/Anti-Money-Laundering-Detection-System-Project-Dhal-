"""Builds the composite Account 360 / Entity Investigation profile used by
Entity Search, Customer & Account 360, and the Case Investigation Workspace.
Centralized here so every page shows the same numbers instead of each
re-deriving its own slightly different aggregation."""

import pandas as pd

from core import db
from core import risk_engine
from core import network_intel as ni


def get_account(account_id: str):
    return db.query_one("SELECT * FROM accounts WHERE account_id = ?", (account_id,))


def get_customer(customer_id: str):
    return db.query_one("SELECT * FROM customers WHERE customer_id = ?", (customer_id,))


def accounts_for_customer(customer_id: str):
    return db.query("SELECT * FROM accounts WHERE customer_id = ?", (customer_id,))


def alerts_for(account_id: str = None, customer_id: str = None):
    if account_id:
        return db.query("SELECT * FROM alerts WHERE account_id = ? ORDER BY created_at DESC", (account_id,))
    return db.query("SELECT * FROM alerts WHERE customer_id = ? ORDER BY created_at DESC", (customer_id,))


def cases_for(account_id: str = None, customer_id: str = None):
    if account_id:
        return db.query("SELECT * FROM cases WHERE account_id = ? ORDER BY created_at DESC", (account_id,))
    return db.query("SELECT * FROM cases WHERE customer_id = ? ORDER BY created_at DESC", (customer_id,))


def account_profile(account_id: str, all_tx: pd.DataFrame = None, G=None, pagerank: dict = None, anomaly_model=None) -> dict | None:
    account = get_account(account_id)
    if not account:
        return None
    customer = get_customer(account["customer_id"]) if account["customer_id"] else None

    if all_tx is None:
        all_tx = ni.load_transactions_df()
    if G is None:
        G = ni.build_graph(all_tx)
    if pagerank is None:
        pagerank = ni.pagerank_scores(G)

    tx_df = risk_engine.account_tx_df(account_id, all_tx)
    incoming = tx_df[tx_df["receiver"] == account_id] if not tx_df.empty else tx_df
    outgoing = tx_df[tx_df["sender"] == account_id] if not tx_df.empty else tx_df
    suspicious = tx_df[tx_df["is_flagged"] == 1] if not tx_df.empty else tx_df

    risk = risk_engine.compute_account_risk(account_id, all_tx, G, pagerank, anomaly_model)
    related = ni.related_entities(G, account_id)
    features = ni.account_features(G, account_id)
    cycles = ni.detect_cycles(G)
    in_cycle = account_id in ni.nodes_in_cycles(cycles)

    return {
        "account": dict(account),
        "customer": dict(customer) if customer else None,
        "tx_df": tx_df,
        "summary": {
            "total_tx": len(tx_df),
            "incoming": len(incoming),
            "outgoing": len(outgoing),
            "total_value": float(tx_df["amount"].sum()) if not tx_df.empty else 0.0,
            "suspicious_count": len(suspicious),
            "suspicious_amount": float(suspicious["amount"].sum()) if not suspicious.empty else 0.0,
            "avg_amount": float(tx_df["amount"].mean()) if not tx_df.empty else 0.0,
        },
        "risk": risk,
        "network": {**features, "in_cycle": in_cycle,
                    "related_senders": related["senders_to_me"], "related_receivers": related["receivers_from_me"]},
        "alerts": alerts_for(account_id=account_id),
        "cases": cases_for(account_id=account_id),
    }


def resolve_query(raw: str):
    """Best-effort resolver for the global entity search bar. Returns
    (entity_type, entity_id) or (None, None)."""
    if not raw:
        return None, None
    q = raw.strip().upper()
    if q.startswith("ACC-"):
        return ("account", q) if get_account(q) else (None, None)
    if q.startswith("CUS-"):
        return ("customer", q) if get_customer(q) else (None, None)
    if q.startswith("TXN-"):
        row = db.query_one("SELECT * FROM transactions WHERE tx_id = ?", (q,))
        return ("transaction", q) if row else (None, None)
    if q.startswith("ALT-"):
        row = db.query_one("SELECT * FROM alerts WHERE alert_id = ?", (q,))
        return ("alert", q) if row else (None, None)
    if q.startswith("CASE-"):
        row = db.query_one("SELECT * FROM cases WHERE case_id = ?", (q,))
        return ("case", q) if row else (None, None)
    # Fuzzy fallback: try partial matches
    acc = db.query_one("SELECT account_id FROM accounts WHERE account_id LIKE ?", (f"%{q}%",))
    if acc:
        return "account", acc["account_id"]
    cust = db.query_one("SELECT customer_id FROM customers WHERE UPPER(full_name) LIKE ?", (f"%{q}%",))
    if cust:
        return "customer", cust["customer_id"]
    return None, None
