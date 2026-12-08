"""System Health — admin-only operational status page: database, Neo4j,
data freshness, record counts, and model status."""

import os
import time
import streamlit as st

from core import ui, db, neo4j_client as n4j

ui.guard("manage_system", "System Health")
ui.page_header("System Health", "Operational status of the platform's data and model layers.")

# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------

st.markdown('<p class="section-title">Database</p>', unsafe_allow_html=True)
db_ok = True
try:
    db.query_one("SELECT 1")
except Exception:
    db_ok = False

size_mb = os.path.getsize(db.DB_PATH) / (1024 * 1024) if os.path.exists(db.DB_PATH) else 0
c1, c2, c3 = st.columns(3)
c1.metric("SQLite Status", "Online" if db_ok else "Error")
c2.metric("File Size", f"{size_mb:.2f} MB")
c3.metric("Path", os.path.basename(db.DB_PATH))

# ---------------------------------------------------------------------------
# Neo4j
# ---------------------------------------------------------------------------

st.markdown('<p class="section-title">Neo4j Graph Database (optional)</p>', unsafe_allow_html=True)
st.caption("Connection is centralized in core/neo4j_client.py and configured via environment variables "
          "(NEO4J_URI, NEO4J_USERNAME, NEO4J_PASSWORD, NEO4J_DATABASE) — never hard-coded credentials. "
          "The platform's default network analytics run on NetworkX and work fully without Neo4j; when "
          "connected, Cypher-backed relationship views and the Cypher Query Explorer become available.")

n1, n2, n3, n4 = st.columns(4)
n1.metric("URI", os.getenv("NEO4J_URI", "bolt://localhost:7687"))
n2.metric("Username", os.getenv("NEO4J_USERNAME", os.getenv("NEO4J_USER", "neo4j")))
n3.metric("Database", os.getenv("NEO4J_DATABASE", "neo4j"))
n4.metric("Last Synced", db.get_meta("neo4j_last_sync_at", "Never"))

nb1, nb2 = st.columns(2)
with nb1:
    test_clicked = st.button(":material/cable: Test Connection")
with nb2:
    sync_clicked = st.button(":material/sync: Sync SQLite Data to Neo4j")

if test_clicked:
    start = time.time()
    ok, err = n4j.is_available(force=True)
    if ok:
        st.markdown(f'<div class="neo4j-badge ok">CONNECTED · {(time.time()-start)*1000:.0f}ms</div>', unsafe_allow_html=True)
    else:
        st.markdown(f'<div class="neo4j-badge fail">UNREACHABLE — {(err or "")[:160]}</div>', unsafe_allow_html=True)
elif sync_clicked:
    from core import demo_data
    try:
        with st.spinner("Syncing customers, accounts and transactions into Neo4j..."):
            counts = demo_data.sync_neo4j(best_effort=False)
        st.markdown('<div class="neo4j-badge ok">SYNC COMPLETE</div>', unsafe_allow_html=True)
        st.json(counts)
    except Exception as e:
        st.markdown(f'<div class="neo4j-badge fail">SYNC FAILED — {str(e)[:200]}</div>', unsafe_allow_html=True)
else:
    ok, err = n4j.is_available()
    if ok:
        st.markdown('<div class="neo4j-badge ok">CONNECTED</div>', unsafe_allow_html=True)
        try:
            st.json(n4j.graph_counts())
        except Exception:
            pass
    else:
        st.markdown(f'<div class="neo4j-badge idle">NOT CONNECTED — using NetworkX in-process engine'
                   f'{" (" + err[:100] + ")" if err else ""}</div>', unsafe_allow_html=True)

# ---------------------------------------------------------------------------
# Data freshness & record counts
# ---------------------------------------------------------------------------

st.markdown('<p class="section-title">Data Freshness</p>', unsafe_allow_html=True)
seeded_at = db.get_meta("demo_data_seeded_at", "Never")
st.write(f"Demo dataset last seeded: **{seeded_at}**")

st.markdown('<p class="section-title">Record Counts</p>', unsafe_allow_html=True)
tables = ["users", "customers", "accounts", "transactions", "alerts", "cases", "case_notes",
          "case_evidence", "audit_log", "rules", "notifications", "reports"]
counts = {t: db.query_one(f"SELECT COUNT(*) c FROM {t}")["c"] for t in tables}
cols = st.columns(4)
for i, (t, c) in enumerate(counts.items()):
    cols[i % 4].metric(t.replace("_", " ").title(), f"{c:,}")

# ---------------------------------------------------------------------------
# Model status
# ---------------------------------------------------------------------------

st.markdown('<p class="section-title">Detection & ML Model Status</p>', unsafe_allow_html=True)
all_tx, G, pagerank, model = ui.get_engine_context()
mc1, mc2, mc3 = st.columns(3)
mc1.metric("Graph Engine", "NetworkX (active)")
mc2.metric("Anomaly Model", "Fitted" if model is not None else "Not fitted")
mc3.metric("Active Rules", db.query_one("SELECT COUNT(*) c FROM rules WHERE active = 1")["c"])
