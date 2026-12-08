"""
Risk Scoring Engine.

Combines four independently-computed, clearly-separated risk components into
one normalized 0-100 score:

    Overall Risk Score = w_rule * RuleScore + w_behavioral * BehavioralScore
                        + w_ml * MLScore     + w_network * NetworkScore

- RuleScore: deterministic threshold rules configurable in the Rules Engine
  (core/db.py `rules` table).
- BehavioralScore: deviation of recent activity from the account's own
  historical baseline (statistical z-score model).
- MLScore: unsupervised anomaly score from an Isolation Forest fitted on
  amount/timing features across the transaction population. This is a
  lightweight, honestly-labeled anomaly model — not a claim of a trained,
  validated production fraud model.
- NetworkScore: relationship risk from the transaction graph (PageRank
  centrality, cycle membership, cluster size) via core/network_intel.py.

Weights are configurable (Rules Engine / Admin) and persisted in the `meta`
table so scoring behavior can be tuned without a code change.
"""

import json
import pandas as pd
from datetime import datetime

from core import db
from core import network_intel as ni

DEFAULT_WEIGHTS = {"rule": 0.40, "behavioral": 0.10, "ml": 0.20, "network": 0.30}

# Points are calibrated so that a single, severe, unambiguous signal (a
# circular fund flow, a structuring pattern) is enough on its own to push
# rule_score into HIGH/CRITICAL territory once weighted — matching how a
# real AML triage rule would behave, rather than requiring several rules to
# co-trigger before an account is taken seriously.
DEFAULT_RULES = [
    dict(rule_code="RULE-001", name="Large Transaction", category="RULE_BASED",
         description="Single transaction amount exceeds the large-value threshold.",
         threshold=500000, risk_points=55, severity="HIGH"),
    dict(rule_code="RULE-002", name="Rapid Transaction Velocity", category="RULE_BASED",
         description="More than N transactions from the same account within 24 hours.",
         threshold=8, risk_points=45, severity="MEDIUM"),
    dict(rule_code="RULE-003", name="Multiple Connected Accounts", category="NETWORK",
         description="Account transacts with an unusually large number of distinct counterparties.",
         threshold=9, risk_points=35, severity="MEDIUM"),
    dict(rule_code="RULE-004", name="Circular Transaction", category="NETWORK",
         description="Account participates in a closed transaction loop of 3+ accounts (funds return to origin).",
         threshold=1, risk_points=70, severity="CRITICAL"),
    dict(rule_code="RULE-005", name="Dormant Account Activity", category="BEHAVIORAL",
         description="A previously inactive account suddenly transacts a large amount.",
         threshold=45, risk_points=50, severity="HIGH"),
    dict(rule_code="RULE-006", name="Structuring / Smurfing", category="RULE_BASED",
         description="Multiple transactions just under the reporting threshold within a short window.",
         threshold=10000, risk_points=65, severity="CRITICAL"),
]


def ensure_default_rules() -> None:
    for r in DEFAULT_RULES:
        if not db.query_one("SELECT id FROM rules WHERE rule_code = ?", (r["rule_code"],)):
            db.execute(
                """INSERT INTO rules (rule_code, name, description, category, threshold, risk_points, severity, active, triggered_count)
                   VALUES (?, ?, ?, ?, ?, ?, ?, 1, 0)""",
                (r["rule_code"], r["name"], r["description"], r["category"], r["threshold"], r["risk_points"], r["severity"]),
            )


def get_weights() -> dict:
    raw = db.get_meta("risk_weights")
    if not raw:
        return dict(DEFAULT_WEIGHTS)
    try:
        return json.loads(raw)
    except Exception:
        return dict(DEFAULT_WEIGHTS)


def set_weights(weights: dict) -> None:
    db.set_meta("risk_weights", json.dumps(weights))


def score_to_level(score: float) -> str:
    if score >= 75:
        return "CRITICAL"
    if score >= 50:
        return "HIGH"
    if score >= 25:
        return "MEDIUM"
    return "LOW"


def account_tx_df(account_id: str, all_tx: pd.DataFrame = None) -> pd.DataFrame:
    if all_tx is None:
        all_tx = ni.load_transactions_df()
    if all_tx.empty:
        return all_tx
    return all_tx[(all_tx["sender"] == account_id) | (all_tx["receiver"] == account_id)].copy()


def _active_rules() -> list:
    return db.query("SELECT * FROM rules WHERE active = 1")


def evaluate_rules(account_id: str, tx_df: pd.DataFrame, G, cycle_nodes: set = None) -> list[dict]:
    """Evaluates every active rule against one account. Returns a list of
    {rule_code, name, severity, points, triggered, detail}.

    `cycle_nodes` (set of account IDs on a detected circular flow) should be
    precomputed once per graph by the caller and reused across accounts -
    cycle detection is comparatively expensive and must not be re-run for
    every single account in a portfolio-wide loop."""
    results = []
    if tx_df.empty:
        tx_df = pd.DataFrame(columns=["amount", "ts", "sender", "receiver", "tx_type"])
    tx_df = tx_df.copy()
    if not tx_df.empty:
        tx_df["ts_parsed"] = pd.to_datetime(tx_df["ts"], errors="coerce")
    outgoing = tx_df[tx_df["sender"] == account_id] if not tx_df.empty else tx_df

    for rule in _active_rules():
        code, points, sev, thr = rule["rule_code"], rule["risk_points"], rule["severity"], rule["threshold"]
        triggered, detail = False, ""

        if code == "RULE-001":
            max_amt = tx_df["amount"].max() if not tx_df.empty else 0
            triggered = bool(max_amt and max_amt >= thr)
            detail = f"Largest transaction: ${max_amt:,.0f} (threshold ${thr:,.0f})"

        elif code == "RULE-002":
            if not outgoing.empty and outgoing["ts_parsed"].notna().any():
                latest = outgoing["ts_parsed"].max()
                window = outgoing[outgoing["ts_parsed"] >= latest - pd.Timedelta(hours=24)]
                triggered = len(window) >= thr
                detail = f"{len(window)} outgoing transactions in 24h (threshold {int(thr)})"
            else:
                detail = "No outgoing activity"

        elif code == "RULE-003":
            counterparties = set(tx_df["sender"]) | set(tx_df["receiver"])
            counterparties.discard(account_id)
            triggered = len(counterparties) >= thr
            detail = f"{len(counterparties)} distinct connected accounts (threshold {int(thr)})"

        elif code == "RULE-004":
            if cycle_nodes is None:
                cycle_nodes = ni.nodes_in_cycles(ni.detect_cycles(G)) if G is not None else set()
            in_cycle = account_id in cycle_nodes
            triggered = in_cycle
            detail = "Account sits on a circular fund-flow path" if in_cycle else "No circular flow detected"

        elif code == "RULE-005":
            if not tx_df.empty and tx_df["ts_parsed"].notna().sum() >= 2:
                sorted_ts = tx_df["ts_parsed"].dropna().sort_values()
                gaps = sorted_ts.diff().dt.days.dropna()
                max_gap = gaps.max() if not gaps.empty else 0
                recent_amount = tx_df.sort_values("ts_parsed").iloc[-1]["amount"] if not tx_df.empty else 0
                triggered = bool(max_gap >= thr and recent_amount >= 100000)
                detail = f"Longest inactivity gap: {int(max_gap)} days, followed by ${recent_amount:,.0f} transaction"
            else:
                detail = "Insufficient history"

        elif code == "RULE-006":
            near_threshold = outgoing[(outgoing["amount"] >= thr * 0.8) & (outgoing["amount"] < thr)] if not outgoing.empty else outgoing
            triggered = len(near_threshold) >= 3
            detail = f"{len(near_threshold)} transactions just under ${thr:,.0f} (structuring pattern)"

        else:
            continue

        results.append({
            "rule_code": code, "name": rule["name"], "severity": sev,
            "points": points if triggered else 0, "triggered": triggered, "detail": detail,
        })

    return results


def behavioral_score(tx_df: pd.DataFrame, account_id: str) -> tuple[float, list[str]]:
    reasons = []
    if tx_df.empty or len(tx_df) < 3:
        return 0.0, reasons
    amounts = tx_df["amount"].astype(float)
    mean, std = amounts.mean(), amounts.std(ddof=0) or 1.0
    latest_amount = amounts.iloc[-1]
    z = abs((latest_amount - mean) / std) if std else 0
    score = 0.0
    if z >= 3:
        score = 100
        reasons.append("Latest transaction amount is a statistical outlier vs. this account's own history (z-score ≥ 3).")
    elif z >= 2:
        score = 65
        reasons.append("Transaction amount significantly exceeds this account's historical behavior.")
    elif z >= 1:
        score = 30
        reasons.append("Transaction amount is moderately above this account's typical range.")

    if not tx_df.empty and "ts" in tx_df.columns:
        ts = pd.to_datetime(tx_df["ts"], errors="coerce").dropna()
        if len(ts) >= 4:
            daily_counts = ts.dt.date.value_counts()
            if daily_counts.max() > daily_counts.mean() * 2.5:
                score = max(score, 55)
                reasons.append("Unusual spike in daily transaction frequency compared to typical activity.")
    return min(score, 100), reasons


def fit_anomaly_model(tx_df: pd.DataFrame):
    from sklearn.ensemble import IsolationForest
    if tx_df.empty or len(tx_df) < 20:
        return None
    feats = pd.DataFrame({
        "amount": tx_df["amount"].astype(float),
        "hour": pd.to_datetime(tx_df["ts"], errors="coerce").dt.hour.fillna(12),
    })
    model = IsolationForest(n_estimators=150, contamination=0.04, random_state=42)
    model.fit(feats)
    return model


def ml_anomaly_score(model, tx_df: pd.DataFrame, account_id: str) -> tuple[float, list[str]]:
    reasons = []
    if model is None or tx_df.empty:
        return 0.0, reasons
    feats = pd.DataFrame({
        "amount": tx_df["amount"].astype(float),
        "hour": pd.to_datetime(tx_df["ts"], errors="coerce").dt.hour.fillna(12),
    })
    raw_scores = model.decision_function(feats)  # lower = more anomalous
    worst = float(raw_scores.min())
    # Normalize: typical IsolationForest decision_function range ~[-0.3, 0.3]
    normalized = max(0.0, min(100.0, (0.25 - worst) / 0.5 * 100))
    if normalized >= 70:
        reasons.append("Unsupervised anomaly model (Isolation Forest) flags this account's activity as a statistical outlier.")
    return normalized, reasons


def network_score(G, account_id: str, pagerank: dict, cycle_nodes: set = None,
                   clusters: list = None, pr_percentiles: dict = None) -> tuple[float, list[str]]:
    """`cycle_nodes`, `clusters` and `pr_percentiles` should be precomputed
    once per graph (see ni.detect_cycles/weakly_connected_clusters/
    pagerank_percentiles) and reused across accounts by the caller."""
    reasons = []
    if G is None or account_id not in G:
        return 0.0, reasons
    feats = ni.account_features(G, account_id)
    if cycle_nodes is None:
        cycle_nodes = ni.nodes_in_cycles(ni.detect_cycles(G))
    in_cycle = account_id in cycle_nodes
    if clusters is None:
        clusters = ni.weakly_connected_clusters(G)
    cluster_size = next((len(c) for c in clusters if account_id in c), 1)

    if pr_percentiles is None:
        pr_percentiles = ni.pagerank_percentiles(pagerank)
    pr_rank_pct = pr_percentiles.get(account_id, 100)

    score = 0.0
    if in_cycle:
        score += 65
        reasons.append("Network analysis identified a suspicious circular flow involving this account.")
    if feats["neighbors"] >= 9:
        score += 30
        reasons.append(f"Connected to {feats['neighbors']} distinct accounts — unusually high network connectivity.")
    if cluster_size >= 15:
        score += 20
        reasons.append(f"Member of a large, tightly-linked transaction cluster ({cluster_size} accounts).")
    if pr_rank_pct <= 5:
        score += 25
        reasons.append("Account ranks among the most central (hub) nodes in the transaction network (PageRank).")
    return min(score, 100), reasons


def compute_account_risk(account_id: str, all_tx: pd.DataFrame = None, G=None, pagerank: dict = None,
                          anomaly_model=None, cycle_nodes: set = None, clusters: list = None,
                          pr_percentiles: dict = None) -> dict:
    """`cycle_nodes`/`clusters`/`pr_percentiles` are expensive, graph-wide
    computations - precompute them once (see core.ui.get_engine_context /
    network_intel helpers) and pass them in when scoring many accounts in a
    loop, rather than letting each call recompute them from scratch."""
    if all_tx is None:
        all_tx = ni.load_transactions_df()
    if G is None:
        G = ni.build_graph(all_tx)
    if pagerank is None:
        pagerank = ni.pagerank_scores(G)
    if anomaly_model is None:
        anomaly_model = fit_anomaly_model(all_tx)
    if cycle_nodes is None:
        cycle_nodes = ni.nodes_in_cycles(ni.detect_cycles(G))
    if clusters is None:
        clusters = ni.weakly_connected_clusters(G)
    if pr_percentiles is None:
        pr_percentiles = ni.pagerank_percentiles(pagerank)

    tx_df = account_tx_df(account_id, all_tx)

    rule_hits = evaluate_rules(account_id, tx_df, G, cycle_nodes)
    rule_points = sum(r["points"] for r in rule_hits)
    rule_score = min(rule_points, 100)

    beh_score, beh_reasons = behavioral_score(tx_df, account_id)
    ml_score, ml_reasons = ml_anomaly_score(anomaly_model, tx_df, account_id)
    net_score, net_reasons = network_score(G, account_id, pagerank, cycle_nodes, clusters, pr_percentiles)

    weights = get_weights()
    total = (
        rule_score * weights.get("rule", DEFAULT_WEIGHTS["rule"])
        + beh_score * weights.get("behavioral", DEFAULT_WEIGHTS["behavioral"])
        + ml_score * weights.get("ml", DEFAULT_WEIGHTS["ml"])
        + net_score * weights.get("network", DEFAULT_WEIGHTS["network"])
    )

    # Severity floor: a single confirmed CRITICAL/HIGH rule (e.g. a genuine
    # circular fund flow, or structuring) is inherently that severe on its
    # own — it shouldn't be diluted below its own severity just because other,
    # unrelated components (behavioral/ML/network) happen to be quiet for an
    # account with limited history. The weighted composite can still push the
    # score higher when multiple signals agree; it just can't push it lower
    # than the worst confirmed rule.
    triggered_severities = {r["severity"] for r in rule_hits if r["triggered"]}
    severity_floor = {"CRITICAL": 75, "HIGH": 50, "MEDIUM": 25, "LOW": 0}
    floor = max((severity_floor.get(s, 0) for s in triggered_severities), default=0)
    total = max(total, floor)

    total = round(min(max(total, 0), 100), 1)

    reasons = [r["detail"] for r in rule_hits if r["triggered"]] + beh_reasons + ml_reasons + net_reasons
    if not reasons:
        reasons = ["No significant risk indicators detected for this account."]

    return {
        "account_id": account_id,
        "total_score": total,
        "level": score_to_level(total),
        "components": {"rule": round(rule_score, 1), "behavioral": round(beh_score, 1),
                        "ml": round(ml_score, 1), "network": round(net_score, 1)},
        "weights": weights,
        "rule_hits": rule_hits,
        "reasons": reasons,
        "computed_at": datetime.now().isoformat(timespec="seconds"),
    }


def explain_text(risk: dict, entity_label: str) -> str:
    lines = [
        f"RISK SCORE: {risk['total_score']:.0f}",
        f"RISK LEVEL: {risk['level']}",
        "",
        f"WHY FLAGGED ({entity_label}):",
    ]
    for r in risk["reasons"]:
        lines.append(f"  • {r}")
    lines.append("")
    lines.append(
        f"Components — Rule: {risk['components']['rule']:.0f} · Behavioral: {risk['components']['behavioral']:.0f} "
        f"· ML Anomaly: {risk['components']['ml']:.0f} · Network: {risk['components']['network']:.0f}"
    )
    return "\n".join(lines)
