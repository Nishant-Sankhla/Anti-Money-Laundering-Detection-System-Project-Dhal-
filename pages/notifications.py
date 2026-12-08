"""Notification Center — critical alerts, case assignments, escalations and
SLA warnings targeted at the current user or their role."""

import streamlit as st

from core import ui, auth
from core import notifications as notif

ui.guard("view_dashboard", "Notifications")
ui.page_header("Notifications", "Everything requiring your attention.")

user = auth.current_user()
rows = notif.for_user(user["username"], user["role"], limit=100)

c1, c2 = st.columns([4, 1])
with c1:
    st.caption(f"{sum(1 for r in rows if not r['read'])} unread of {len(rows)} total")
with c2:
    if st.button(":material/done_all: Mark all read", use_container_width=True):
        notif.mark_all_read(user["username"], user["role"])
        st.rerun()

ICONS = {
    "CRITICAL_ALERT": ":material/priority_high:", "CASE_ASSIGNED": ":material/work:",
    "ESCALATION": ":material/trending_up:", "SLA": ":material/schedule:",
    "OVERDUE": ":material/warning:", "INVESTIGATION_COMPLETED": ":material/check_circle:",
}

if not rows:
    ui.empty_state("No notifications yet.")
else:
    for n in rows:
        icon = ICONS.get(n["ntype"], ":material/notifications:")
        style = "font-weight:700;" if not n["read"] else "opacity:0.6;"
        cols = st.columns([0.5, 4, 1.2, 1])
        cols[0].markdown(icon)
        cols[1].markdown(f'<span style="{style}">{n["message"]}</span>', unsafe_allow_html=True)
        cols[2].caption(ui.fmt_dt(n["created_at"]))
        with cols[3]:
            if not n["read"] and st.button("Mark read", key=f"read_{n['id']}"):
                notif.mark_read(n["id"])
                st.rerun()
