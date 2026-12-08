"""Cypher Query Explorer — predefined, parameterized graph queries for
authorized users (Admin / AML Manager). Normal users never see a raw query
box; every predefined query is a reviewed function in core/neo4j_client.py,
run with bound parameters, never string-built from user input."""

import time
import pandas as pd
import streamlit as st

from core import ui, auth, db
from core import neo4j_client as n4j
from core.audit import log_action

ui.guard("run_cypher_queries", "Cypher Query Explorer")
ui.page_header("Cypher Query Explorer", "Run reviewed, parameterized Cypher queries against the Neo4j graph.")

user = auth.current_user()

ok, err = n4j.is_available()
if not ok:
    st.warning(f":material/cable_off: Neo4j is not connected — {err or 'no server reachable'}. "
              "Configure NEO4J_URI / NEO4J_USERNAME / NEO4J_PASSWORD and sync from **Administration → System Health**.")
    st.stop()

counts = n4j.graph_counts()
c1, c2, c3, c4 = st.columns(4)
c1.metric("Customers", counts.get("customers", 0))
c2.metric("Accounts", counts.get("accounts", 0))
c3.metric("OWNS edges", counts.get("owns", 0))
c4.metric("TRANSACTS edges", counts.get("transacts", 0))

st.markdown("---")

catalog = {q["name"]: q for q in n4j.PREDEFINED_QUERIES}
account_options = [r["account_id"] for r in db.query("SELECT account_id FROM accounts ORDER BY risk_score DESC")]
customer_options = [r["customer_id"] for r in db.query("SELECT customer_id FROM customers ORDER BY risk_score DESC")]

query_name = st.selectbox("Predefined query", list(catalog.keys()))
spec = catalog[query_name]
st.caption(spec["description"])

param_values = {}
cols = st.columns(min(len(spec["params"]) + 1, 4))
for i, p in enumerate(spec["params"]):
    with cols[i % len(cols)]:
        if p["type"] == "account":
            param_values[p["name"]] = st.selectbox(p["label"], account_options, key=f"p_{p['name']}")
        elif p["type"] == "account_optional":
            param_values[p["name"]] = st.selectbox(p["label"], ["(all accounts)"] + account_options, key=f"p_{p['name']}")
            if param_values[p["name"]] == "(all accounts)":
                param_values[p["name"]] = ""
        elif p["type"] == "customer":
            param_values[p["name"]] = st.selectbox(p["label"], customer_options, key=f"p_{p['name']}")
        elif p["type"] == "int":
            param_values[p["name"]] = st.number_input(p["label"], min_value=p.get("min", 1), max_value=p.get("max", 100),
                                                        value=p.get("default", 1), key=f"p_{p['name']}")
        elif p["type"] == "choice":
            param_values[p["name"]] = st.selectbox(p["label"], p["choices"], key=f"p_{p['name']}")
with cols[len(spec["params"]) % len(cols)]:
    limit = st.number_input("Result limit", min_value=5, max_value=500, value=50, key="p_limit")
param_values["limit"] = limit

with st.expander(":material/code: Cypher (parameterized — shown for transparency)"):
    st.code(spec["cypher"], language="cypher")

if st.button(":material/play_arrow: Run Query", type="primary"):
    missing = [p["label"] for p in spec["params"] if p["type"] in ("account", "customer") and not param_values.get(p["name"])]
    if missing:
        st.error(f"Please select a value for: {', '.join(missing)}")
    else:
        try:
            t0 = time.time()
            rows = spec["run"](param_values)
            elapsed_ms = (time.time() - t0) * 1000
            rows = [r for r in rows if r is not None]
            log_action(user["username"], "CYPHER_QUERY_RUN", "neo4j", spec["key"], None, str(param_values))
            st.success(f"{len(rows)} row(s) in {elapsed_ms:.0f}ms")
            if rows:
                df = pd.json_normalize(rows)
                st.dataframe(df, use_container_width=True, hide_index=True)
                st.download_button(":material/download: Download CSV", df.to_csv(index=False).encode("utf-8"),
                                   file_name=f"{spec['key']}.csv", mime="text/csv")
            else:
                ui.empty_state("Query ran successfully but returned no rows.")
        except n4j.Neo4jUnavailable as e:
            st.error(f"Neo4j became unreachable while running this query: {e}")
        except Exception as e:
            st.error(f"Query failed: {e}")

# ---------------------------------------------------------------------------
# Admin-only ad-hoc read query (safety-checked, never for normal users)
# ---------------------------------------------------------------------------

if auth.current_role() == auth.ROLE_ADMIN:
    st.markdown("---")
    with st.expander(":material/terminal: Advanced: Ad-hoc Read Query (Admin only)"):
        st.caption("Full Cypher access for administrators only. Statements containing write/schema keywords "
                  "(CREATE, MERGE, DELETE, SET, REMOVE, DROP, LOAD CSV, ...) are rejected before execution.")
        adhoc = st.text_area("Cypher", value="MATCH (a:Account) RETURN a.account_id, a.risk_level LIMIT 25", height=100)
        if st.button(":material/play_arrow: Run Ad-hoc Query"):
            if not n4j.is_read_only_cypher(adhoc):
                st.error("This query contains a write/schema keyword and was blocked. The Explorer only allows read queries.")
            else:
                try:
                    t0 = time.time()
                    rows = n4j.run_query(adhoc, {})
                    elapsed_ms = (time.time() - t0) * 1000
                    log_action(user["username"], "CYPHER_ADHOC_QUERY_RUN", "neo4j", "adhoc", None, adhoc[:200])
                    st.success(f"{len(rows)} row(s) in {elapsed_ms:.0f}ms")
                    if rows:
                        st.dataframe(pd.json_normalize(rows), use_container_width=True, hide_index=True)
                except Exception as e:
                    st.error(f"Query failed: {e}")
