"""Live Transaction Monitor — a self-running feed of incoming transactions,
screened the instant they arrive against the same rule thresholds, ML
anomaly model and account risk profiles the rest of the platform uses,
instead of only being scored in an overnight batch.

The simulation itself is session-only (nothing is written to the shared
demo database just by watching the feed) — an analyst has to deliberately
escalate a specific flagged transaction for it to become a real, traceable
alert elsewhere in the platform (Alert Center, Entity Search, Transaction
Intelligence)."""

import json
import random
import uuid
from datetime import datetime

import pandas as pd
import streamlit as st

from core import ui, auth, db, risk_engine
from core.audit import log_action
from core import notifications as notif

ui.guard("investigate", "Live Transaction Monitor")
user = auth.current_user()
can_act = user["role"] in (auth.ROLE_ADMIN, auth.ROLE_MANAGER, auth.ROLE_ANALYST)

ui.hero_banner(
    eyebrow="REAL-TIME DETECTION",
    title="Live Transaction Monitor",
    subtitle="Every incoming transaction is screened the instant it arrives — rule thresholds, behavioral "
             "velocity, ML anomaly scoring and standing account risk, with no batch delay.",
)

accounts = db.query("SELECT account_id, risk_level FROM accounts")
if not accounts:
    ui.empty_state("No accounts available to simulate against — seed demo data first.")
    st.stop()

ACCOUNT_IDS = [a["account_id"] for a in accounts]
ACCOUNT_RISK = {a["account_id"]: a["risk_level"] for a in accounts}
HIGH_RISK_IDS = [a for a, lvl in ACCOUNT_RISK.items() if lvl in ("HIGH", "CRITICAL")] or ACCOUNT_IDS
TX_TYPES = ["TRANSFER", "CASH_OUT", "CASH_IN", "PAYMENT", "DEBIT"]
CHANNELS = ["Online Banking", "Mobile App", "Wire", "ATM", "Branch"]

# The live scorer reuses the *same* thresholds configured in the Rules &
# Risk Engine rather than hardcoding its own — so the live feed and the
# batch engine can never quietly disagree about what counts as "large" or
# "structuring".
_large_rule = db.query_one("SELECT threshold FROM rules WHERE rule_code = 'RULE-001'")
_structuring_rule = db.query_one("SELECT threshold FROM rules WHERE rule_code = 'RULE-006'")
LARGE_TX_THRESHOLD = _large_rule["threshold"] if _large_rule else 500000
STRUCTURING_THRESHOLD = _structuring_rule["threshold"] if _structuring_rule else 10000

_, G, pagerank, anomaly_model = ui.get_engine_context()

if "live_feed" not in st.session_state:
    st.session_state.live_feed = []
if "live_stats" not in st.session_state:
    st.session_state.live_stats = {"processed": 0, "flagged": 0, "volume": 0.0}
if "live_running" not in st.session_state:
    st.session_state.live_running = True
if "live_speed" not in st.session_state:
    st.session_state.live_speed = "Normal"


def _new_synthetic_tx() -> dict:
    """One plausible transaction between two existing demo accounts. A
    deliberate slice draws from the high-risk pool or mints a structuring-
    sized amount, so the feed actually has something to catch instead of
    being uniformly clean."""
    roll = random.random()
    sender = random.choice(ACCOUNT_IDS)
    receiver = random.choice([a for a in ACCOUNT_IDS if a != sender])

    if roll < 0.05:
        sender = random.choice(HIGH_RISK_IDS)
        amount = round(random.uniform(LARGE_TX_THRESHOLD * 0.6, LARGE_TX_THRESHOLD * 1.8), 2)
    elif roll < 0.12:
        amount = round(random.uniform(STRUCTURING_THRESHOLD * 0.82, STRUCTURING_THRESHOLD * 0.99), 2)
    else:
        amount = round(min(random.lognormvariate(7.4, 1.15), LARGE_TX_THRESHOLD * 0.9), 2)

    return {
        "tx_id": f"LIVE-{uuid.uuid4().hex[:10].upper()}",
        "sender": sender, "receiver": receiver, "amount": amount,
        "tx_type": random.choice(TX_TYPES), "channel": random.choice(CHANNELS),
        "ts": datetime.now(),
    }


def _score_live_tx(tx: dict, recent_by_sender: list[dict]) -> dict:
    points, reasons = 0, []

    if tx["amount"] >= LARGE_TX_THRESHOLD:
        points += 55
        reasons.append(f"Large transaction: {ui.fmt_money(tx['amount'])} exceeds the "
                        f"{ui.fmt_money(LARGE_TX_THRESHOLD)} threshold (RULE-001).")

    near = [t for t in recent_by_sender if STRUCTURING_THRESHOLD * 0.8 <= t["amount"] < STRUCTURING_THRESHOLD]
    if len(near) >= 3:
        points += 65
        reasons.append(f"{len(near)} transactions from {tx['sender']} just under "
                        f"{ui.fmt_money(STRUCTURING_THRESHOLD)} this session — structuring pattern (RULE-006).")

    if len(recent_by_sender) >= 8:
        points += 40
        reasons.append(f"{len(recent_by_sender)} transactions from {tx['sender']} in the last few minutes — "
                        f"abnormal velocity (RULE-002).")

    sender_level = ACCOUNT_RISK.get(tx["sender"], "LOW")
    if sender_level in ("HIGH", "CRITICAL"):
        points += 30
        reasons.append(f"Sender {tx['sender']} already carries a {sender_level} standing risk profile.")

    if tx["sender"] in G:
        degree = G.degree(tx["sender"])
        if degree >= 9:
            points += 20
            reasons.append(f"Sender is connected to {degree} distinct accounts in the transaction graph.")

    if anomaly_model is not None:
        feats = pd.DataFrame({"amount": [tx["amount"]], "hour": [tx["ts"].hour]})
        raw = anomaly_model.decision_function(feats)[0]
        normalized = max(0.0, min(100.0, (0.25 - raw) / 0.5 * 100))
        if normalized >= 70:
            points += 35
            reasons.append("Unsupervised anomaly model (Isolation Forest) flags this transaction as a statistical outlier.")

    score = min(points, 100)
    return {"score": score, "level": risk_engine.score_to_level(score),
            "reasons": reasons or ["No significant risk indicators — consistent with normal activity."]}


def _escalate(tx: dict, verdict: dict) -> str:
    """Persists this *one* flagged transaction into the shared database so
    it's traceable everywhere else in the platform. The rest of the live
    feed stays session-only — escalation is the deliberate boundary between
    "just watching the simulation" and "this is now part of the case
    record"."""
    db.execute(
        """INSERT OR IGNORE INTO transactions
           (tx_id, sender, receiver, amount, currency, tx_type, channel, location, ts, is_fraud, is_flagged, risk_score, scenario)
           VALUES (?, ?, ?, ?, 'USD', ?, ?, '', ?, 0, 1, ?, 'LIVE_MONITOR')""",
        (tx["tx_id"], tx["sender"], tx["receiver"], tx["amount"], tx["tx_type"], tx["channel"],
         tx["ts"].isoformat(timespec="seconds"), verdict["score"]),
    )
    n = db.query_one("SELECT COUNT(*) c FROM alerts")["c"]
    alert_id = f"ALT-LIVE-{n + 1:04d}"
    acc = db.query_one("SELECT customer_id FROM accounts WHERE account_id = ?", (tx["sender"],))
    db.execute(
        """INSERT INTO alerts (alert_id, tx_id, customer_id, account_id, alert_type, risk_score, severity, status, reasons, created_at, assigned_to)
           VALUES (?, ?, ?, ?, ?, ?, ?, 'NEW', ?, ?, NULL)""",
        (alert_id, tx["tx_id"], acc["customer_id"] if acc else None, tx["sender"],
         (verdict["reasons"][0][:60] if verdict["reasons"] else "Live monitor detection"),
         verdict["score"], verdict["level"], json.dumps(verdict["reasons"]), db.now_iso()),
    )
    log_action(user["username"], "LIVE_ALERT_CREATED", "alert", alert_id, None, tx["tx_id"])
    if verdict["level"] == "CRITICAL":
        notif.notify(f"New CRITICAL alert {alert_id} from Live Monitor ({tx['sender']})", "CRITICAL_ALERT", role="ADMIN")
    return alert_id


# ---------------------------------------------------------------------------
# Controls
# ---------------------------------------------------------------------------

ctrl1, ctrl2, ctrl3, ctrl4 = st.columns([1.1, 1.3, 1.1, 1.5])
with ctrl1:
    st.toggle("Live feed", key="live_running")
with ctrl2:
    st.select_slider("Speed", options=["Slow", "Normal", "Fast"], key="live_speed")
with ctrl3:
    if st.button(":material/restart_alt: Reset feed", use_container_width=True):
        st.session_state.live_feed = []
        st.session_state.live_stats = {"processed": 0, "flagged": 0, "volume": 0.0}
        st.rerun()
with ctrl4:
    status_html = ('<span class="live-dot"></span><span class="live-label">STREAMING LIVE</span>'
                   if st.session_state.live_running else
                   '<span class="status-badge status-muted">PAUSED</span>')
    st.markdown(f'<div style="text-align:right;padding-top:10px;">{status_html}</div>', unsafe_allow_html=True)

_INTERVAL = {"Slow": 5, "Normal": 2.5, "Fast": 1.0}[st.session_state.live_speed]


@st.fragment(run_every=_INTERVAL if st.session_state.live_running else None)
def live_feed_fragment():
    if st.session_state.live_running:
        for _ in range(random.randint(1, 2)):
            tx = _new_synthetic_tx()
            recent_by_sender = [e["tx"] for e in st.session_state.live_feed if e["tx"]["sender"] == tx["sender"]][:20]
            verdict = _score_live_tx(tx, recent_by_sender)
            st.session_state.live_feed.insert(0, {"tx": tx, "verdict": verdict, "escalated": False})
            st.session_state.live_feed = st.session_state.live_feed[:60]

            stats = st.session_state.live_stats
            stats["processed"] += 1
            stats["volume"] += tx["amount"]
            if verdict["level"] in ("HIGH", "CRITICAL"):
                stats["flagged"] += 1

    stats = st.session_state.live_stats
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Screened (session)", f"{stats['processed']:,}")
    k2.metric("Flagged High/Critical", f"{stats['flagged']:,}", delta_color="inverse")
    k3.metric("Volume Screened", ui.fmt_money(stats["volume"]))
    rate = (stats["flagged"] / stats["processed"] * 100) if stats["processed"] else 0.0
    k4.metric("Flag Rate (session)", f"{rate:.1f}%")

    st.markdown("<div style='height:10px'></div>", unsafe_allow_html=True)

    if not st.session_state.live_feed:
        ui.empty_state("Waiting for the first transaction..." if st.session_state.live_running else "Feed is paused — toggle Live feed on to start.")
        return

    # A single flex row per transaction (not st.columns) so the feed reads
    # as one compact ticker line on desktop *and* wraps gracefully on a
    # phone — six separate st.columns() blocks per row look fine wide but
    # stack into six full-width strips per transaction on mobile, which
    # turns a 25-row feed into an unreadable, unscrollable wall.
    for entry in st.session_state.live_feed[:25]:
        tx, verdict = entry["tx"], entry["verdict"]
        st.markdown(
            f"""
            <div class="live-row">
              <span class="live-row-time">{tx["ts"].strftime("%H:%M:%S")}</span>
              <span class="live-row-accounts">{tx["sender"]} → {tx["receiver"]}</span>
              <span class="live-row-amount">{ui.fmt_money(tx["amount"])}</span>
              <span class="live-row-type">{tx["tx_type"].title()}</span>
              {ui.risk_badge(verdict["level"])}
            </div>
            """,
            unsafe_allow_html=True,
        )
        if entry["escalated"]:
            st.caption(":material/check_circle: Escalated")
        elif verdict["level"] in ("HIGH", "CRITICAL") and can_act:
            if st.button(":material/flag: Escalate to Alert Center", key=f"esc_{tx['tx_id']}"):
                alert_id = _escalate(tx, verdict)
                entry["escalated"] = True
                st.toast(f"Alert {alert_id} created from {tx['tx_id']}", icon=":material/task_alt:")
        if verdict["level"] != "LOW":
            st.markdown(f'<div class="reason-chip" style="font-size:0.78rem;margin:2px 0 10px;">{verdict["reasons"][0]}</div>', unsafe_allow_html=True)


live_feed_fragment()
