"""Audit Log — complete, append-only audit trail. Not editable or deletable
from the UI by design."""

import pandas as pd
import streamlit as st

from core import ui, db

ui.guard("view_audit_log", "Audit Logs")
ui.page_header("Audit Log", "Complete, append-only record of platform activity.")

f1, f2, f3 = st.columns(3)
with f1:
    users = [r["username"] for r in db.query("SELECT DISTINCT username FROM audit_log ORDER BY username")]
    user_filter = st.selectbox("User", ["All"] + users)
with f2:
    actions = [r["action"] for r in db.query("SELECT DISTINCT action FROM audit_log ORDER BY action")]
    action_filter = st.selectbox("Action", ["All"] + actions)
with f3:
    entities = [r["entity"] for r in db.query("SELECT DISTINCT entity FROM audit_log ORDER BY entity")]
    entity_filter = st.selectbox("Entity", ["All"] + entities)

sql = "SELECT * FROM audit_log WHERE 1=1"
params = []
if user_filter != "All":
    sql += " AND username = ?"; params.append(user_filter)
if action_filter != "All":
    sql += " AND action = ?"; params.append(action_filter)
if entity_filter != "All":
    sql += " AND entity = ?"; params.append(entity_filter)
sql += " ORDER BY ts DESC LIMIT 1000"

rows = db.query(sql, tuple(params))
st.caption(f"{len(rows)} audit entries (most recent 1,000)")
if rows:
    adf = pd.DataFrame([dict(r) for r in rows])[["ts", "username", "action", "entity", "entity_id", "prev_value", "new_value"]]
    st.dataframe(adf, use_container_width=True, hide_index=True)
else:
    ui.empty_state("No audit activity recorded yet.")
