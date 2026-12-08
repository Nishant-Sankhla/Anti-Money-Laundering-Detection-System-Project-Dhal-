"""Detection Engine — Rules Engine, risk-scoring weight configuration, and
anomaly (ML) model status. Editing is restricted to Admin / AML Manager;
everyone with investigate access can view current configuration."""

import pandas as pd
import streamlit as st

from core import ui, auth, db, risk_engine
from core import network_intel as ni
from core.audit import log_action

ui.guard("investigate", "Detection Engine")
ui.page_header("Detection Engine", "Rule thresholds, composite risk-score weighting, and anomaly model status.")

user = auth.current_user()
role = user["role"]
can_manage = auth.has_permission(role, "manage_rules")

all_tx, G, pagerank, model = ui.get_engine_context()

tab_rules, tab_weights, tab_ml = st.tabs([
    ":material/rule: Rules Engine", ":material/tune: Risk Scoring Weights", ":material/model_training: Anomaly Detection",
])

# ---------------------------------------------------------------------------
# Rules
# ---------------------------------------------------------------------------

with tab_rules:
    if not can_manage:
        st.caption("Read-only view — Admin or AML Manager access is required to edit rules.")

    rules = db.query("SELECT * FROM rules ORDER BY rule_code")
    rdf = pd.DataFrame([dict(r) for r in rules])

    # Live evaluation: how many accounts currently trip each rule.
    # Cycle detection is precomputed once and reused for every account below.
    cycle_nodes = ni.nodes_in_cycles(ni.detect_cycles(G))
    accounts = [r["account_id"] for r in db.query("SELECT account_id FROM accounts")]
    trigger_counts = {r["rule_code"]: 0 for r in rules}
    for acc in accounts:
        tx_df = risk_engine.account_tx_df(acc, all_tx)
        for hit in risk_engine.evaluate_rules(acc, tx_df, G, cycle_nodes):
            if hit["triggered"]:
                trigger_counts[hit["rule_code"]] = trigger_counts.get(hit["rule_code"], 0) + 1
    rdf["accounts_triggering_now"] = rdf["rule_code"].map(trigger_counts)

    display_cols = ["rule_code", "name", "category", "description", "threshold", "risk_points", "severity", "active", "accounts_triggering_now"]
    if can_manage:
        edited = st.data_editor(
            rdf[display_cols], use_container_width=True, hide_index=True, key="rules_editor",
            disabled=["rule_code", "accounts_triggering_now"],
            column_config={"active": st.column_config.CheckboxColumn("Active")},
        )
        if st.button(":material/save: Save Rule Changes", type="primary"):
            for _, row in edited.iterrows():
                db.execute(
                    "UPDATE rules SET name=?, description=?, threshold=?, risk_points=?, severity=?, active=? WHERE rule_code=?",
                    (row["name"], row["description"], float(row["threshold"]), float(row["risk_points"]),
                     row["severity"], int(bool(row["active"])), row["rule_code"]),
                )
            log_action(user["username"], "RULES_UPDATED", "rules", "bulk", None, None)
            st.success("Rules updated. Recompute risk scores below to apply changes.")
    else:
        st.dataframe(rdf[display_cols], use_container_width=True, hide_index=True)

    st.caption("“Accounts triggering now” is a live re-evaluation against the current dataset — not a historical alert count.")

# ---------------------------------------------------------------------------
# Weights
# ---------------------------------------------------------------------------

with tab_weights:
    st.caption("Overall Risk Score = w₁·Rule + w₂·Behavioral + w₃·ML Anomaly + w₄·Network. Weights are normalized automatically.")
    weights = risk_engine.get_weights()

    if can_manage:
        w1 = st.slider("Rule-based weight", 0.0, 1.0, weights["rule"], 0.05)
        w2 = st.slider("Behavioral weight", 0.0, 1.0, weights["behavioral"], 0.05)
        w3 = st.slider("ML anomaly weight", 0.0, 1.0, weights["ml"], 0.05)
        w4 = st.slider("Network weight", 0.0, 1.0, weights["network"], 0.05)
        total_w = w1 + w2 + w3 + w4
        st.caption(f"Sum: {total_w:.2f} (will be normalized to 1.00 on save)")

        if st.button(":material/save: Save Weights", type="primary"):
            norm = total_w or 1.0
            new_weights = {"rule": w1 / norm, "behavioral": w2 / norm, "ml": w3 / norm, "network": w4 / norm}
            risk_engine.set_weights(new_weights)
            log_action(user["username"], "RISK_WEIGHTS_UPDATED", "risk_engine", "weights", weights, new_weights)
            st.success("Weights saved. Recompute risk scores to apply.")

        if st.button(":material/refresh: Recompute All Risk Scores Now"):
            from core import demo_data
            with st.spinner("Recomputing account and customer risk scores..."):
                demo_data.recompute_all_risk_scores()
                demo_data.sync_neo4j(best_effort=True)
            log_action(user["username"], "RISK_SCORES_RECOMPUTED", "system", "all_accounts", None, None)
            st.cache_resource.clear()
            st.success("Risk scores recomputed across all accounts and customers (and re-synced to Neo4j, if connected).")
    else:
        st.write(f"Rule: **{weights['rule']:.2f}** · Behavioral: **{weights['behavioral']:.2f}** · "
                f"ML: **{weights['ml']:.2f}** · Network: **{weights['network']:.2f}**")

# ---------------------------------------------------------------------------
# ML status
# ---------------------------------------------------------------------------

with tab_ml:
    st.markdown('<p class="section-title">Unsupervised Anomaly Model</p>', unsafe_allow_html=True)
    if model is None:
        st.warning("Anomaly model not fitted — insufficient transaction volume (needs ≥ 20 transactions).")
    else:
        st.success("Isolation Forest anomaly model is fitted and active.")
        c1, c2, c3 = st.columns(3)
        c1.metric("Training transactions", f"{len(all_tx):,}")
        c2.metric("Estimators", "150")
        c3.metric("Contamination", "4%")
        st.caption(
            "This is a lightweight, unsupervised statistical anomaly model (scikit-learn Isolation Forest) trained "
            "on transaction amount and time-of-day features. It is a demonstration-grade heuristic, not a validated, "
            "production-certified fraud model — treat its output as one signal among four, not a standalone verdict."
        )
