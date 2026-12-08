"""Alert Center — inbox, critical alerts and alert analytics with full
triage workflow (assign, reassign, escalate, resolve, mark false positive)."""

import json
import pandas as pd
import plotly.express as px
import streamlit as st

from core import ui, auth, db
from core.audit import log_action
from core import notifications as notif

ui.guard("view_alerts", "Alert Center")
ui.hero_banner(
    eyebrow="SUSPICIOUS ACTIVITY TRIAGE",
    title="Alert Center",
    subtitle="Triage inbox for system-generated suspicious activity alerts — assign, escalate, resolve.",
)

user = auth.current_user()
role = user["role"]
can_act = role in (auth.ROLE_ADMIN, auth.ROLE_MANAGER, auth.ROLE_ANALYST)
STATUSES = ["NEW", "ASSIGNED", "UNDER REVIEW", "ESCALATED", "RESOLVED", "FALSE POSITIVE"]
ANALYSTS = ["analyst", "investigator", "manager"]


def _alert_row_actions(a, key_prefix):
    cols = st.columns([1.3, 1, 1, 1, 1.3])
    with cols[0]:
        new_assignee = st.selectbox("Assign to", ["Unassigned"] + ANALYSTS,
                                     index=(ANALYSTS.index(a["assigned_to"]) + 1) if a["assigned_to"] in ANALYSTS else 0,
                                     key=f"{key_prefix}_assignee", label_visibility="collapsed")
    with cols[1]:
        if st.button("Assign", key=f"{key_prefix}_assign", use_container_width=True):
            target = None if new_assignee == "Unassigned" else new_assignee
            db.execute("UPDATE alerts SET assigned_to = ?, status = ? WHERE alert_id = ?",
                       (target, "ASSIGNED" if target else "NEW", a["alert_id"]))
            log_action(user["username"], "ALERT_ASSIGNED", "alert", a["alert_id"], a["assigned_to"], target)
            if target:
                notif.notify(f"Alert {a['alert_id']} assigned to you", "CASE_ASSIGNED", username=target)
            st.rerun()
    with cols[2]:
        if st.button(":material/priority_high: Escalate", key=f"{key_prefix}_esc", use_container_width=True):
            db.execute("UPDATE alerts SET status = 'ESCALATED' WHERE alert_id = ?", (a["alert_id"],))
            log_action(user["username"], "ALERT_ESCALATED", "alert", a["alert_id"], a["status"], "ESCALATED")
            st.rerun()
    with cols[3]:
        if st.button(":material/check_circle: Resolve", key=f"{key_prefix}_res", use_container_width=True):
            db.execute("UPDATE alerts SET status = 'RESOLVED' WHERE alert_id = ?", (a["alert_id"],))
            log_action(user["username"], "ALERT_RESOLVED", "alert", a["alert_id"], a["status"], "RESOLVED")
            st.rerun()
    with cols[4]:
        if st.button(":material/block: False Positive", key=f"{key_prefix}_fp", use_container_width=True):
            db.execute("UPDATE alerts SET status = 'FALSE POSITIVE' WHERE alert_id = ?", (a["alert_id"],))
            log_action(user["username"], "ALERT_FALSE_POSITIVE", "alert", a["alert_id"], a["status"], "FALSE POSITIVE")
            st.rerun()


def _render_alert_list(rows, key_prefix):
    if not rows:
        ui.empty_state("No alerts match the current filters.")
        return
    for a in rows:
        age_days = 0
        try:
            age_days = (pd.Timestamp.now() - pd.to_datetime(a["created_at"])).days
        except Exception:
            pass
        sla_flag = " · :material/schedule: SLA at risk" if age_days >= 5 and a["status"] not in ("RESOLVED", "FALSE POSITIVE") else ""
        header = (f"{a['alert_id']} — {a['alert_type']} · {a['account_id']} · "
                  f"risk {a['risk_score']:.0f} · {age_days}d old{sla_flag}")
        with st.expander(header):
            top = st.columns([1, 1, 1, 1])
            top[0].markdown(ui.risk_badge(a["severity"]), unsafe_allow_html=True)
            top[1].markdown(ui.status_badge(a["status"]), unsafe_allow_html=True)
            top[2].write(f"Assigned: **{a['assigned_to'] or 'Unassigned'}**")
            top[3].write(f"Created: {ui.fmt_dt(a['created_at'])}")

            try:
                reasons = json.loads(a["reasons"]) if a["reasons"] else []
            except Exception:
                reasons = []
            for r in reasons[:5]:
                st.markdown(f'<div class="reason-chip">{r}</div>', unsafe_allow_html=True)

            # Neo4j lookup is opt-in per alert (a button, not run automatically for
            # every row) — an expander's body still executes on every rerun even
            # while collapsed, so eagerly querying Neo4j for all listed alerts
            # would fire one query per alert on every single page load.
            if st.button(":material/hub: Show Network (Neo4j)", key=f"{key_prefix}_{a['alert_id']}_n4j"):
                ui.render_neo4j_account_panel(a["account_id"], heading="Related Network (Neo4j)")

            if can_act:
                _alert_row_actions(a, f"{key_prefix}_{a['alert_id']}")
            if st.button(":material/travel_explore: Open Investigation", key=f"{key_prefix}_{a['alert_id']}_inv"):
                st.session_state["entity_search_prefill"] = a["account_id"]
                st.switch_page("pages/entity_search.py")


tab_inbox, tab_critical, tab_analytics = st.tabs([
    ":material/inbox: Alert Inbox", ":material/priority_high: Critical Alerts", ":material/bar_chart: Alert Analytics",
])

with tab_inbox:
    fc1, fc2, fc3 = st.columns([1, 1, 2])
    with fc1:
        sev_filter = st.selectbox("Severity", ["All", "CRITICAL", "HIGH", "MEDIUM", "LOW"], key="inbox_sev")
    with fc2:
        status_filter = st.selectbox("Status", ["All"] + STATUSES, key="inbox_status")
    with fc3:
        search = st.text_input("Search alert / account ID", key="inbox_search")

    sql = "SELECT * FROM alerts WHERE 1=1"
    params = []
    if sev_filter != "All":
        sql += " AND severity = ?"; params.append(sev_filter)
    if status_filter != "All":
        sql += " AND status = ?"; params.append(status_filter)
    if search:
        sql += " AND (alert_id LIKE ? OR account_id LIKE ?)"; params += [f"%{search}%", f"%{search}%"]
    sql += " ORDER BY created_at DESC"

    rows = db.query(sql, tuple(params))
    st.caption(f"{len(rows)} alerts")
    _render_alert_list(rows, "inbox")

with tab_critical:
    rows = db.query("SELECT * FROM alerts WHERE severity = 'CRITICAL' ORDER BY created_at DESC")
    st.caption(f"{len(rows)} critical-severity alerts requiring priority attention")
    _render_alert_list(rows, "crit")

with tab_analytics:
    all_alerts = db.query("SELECT * FROM alerts")
    if not all_alerts:
        ui.empty_state("No alert data yet.")
    else:
        adf = pd.DataFrame([dict(r) for r in all_alerts])
        colors = ui.plot_colors()
        chart_template = "plotly_dark" if st.session_state.theme == "dark" else "plotly_white"
        ac1, ac2 = st.columns(2)
        with ac1:
            st.markdown('<p class="section-title">Alerts by Severity</p>', unsafe_allow_html=True)
            sdf = adf.groupby("severity").size().reset_index(name="count")
            fig = px.bar(sdf, x="severity", y="count", template=chart_template, color="severity",
                         color_discrete_map={"CRITICAL": colors["danger"], "HIGH": colors["warning"],
                                              "MEDIUM": colors["secondary"], "LOW": colors["safe"]})
            fig.update_layout(paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)", height=300, showlegend=False)
            st.plotly_chart(fig, use_container_width=True)
        with ac2:
            st.markdown('<p class="section-title">Alerts by Status</p>', unsafe_allow_html=True)
            tdf = adf.groupby("status").size().reset_index(name="count")
            fig2 = px.pie(tdf, names="status", values="count", hole=0.5, template=chart_template)
            fig2.update_layout(paper_bgcolor="rgba(0,0,0,0)", plot_bgcolor="rgba(0,0,0,0)", height=300)
            st.plotly_chart(fig2, use_container_width=True)

        st.markdown('<p class="section-title">Alert Types</p>', unsafe_allow_html=True)
        typedf = adf.groupby("alert_type").size().reset_index(name="count").sort_values("count", ascending=False)
        fig3 = px.bar(typedf, y="alert_type", x="count", orientation="h", template=chart_template,
                      color_discrete_sequence=[colors["primary"]])
        fig3.update_layout(yaxis={"categoryorder": "total ascending"}, paper_bgcolor="rgba(0,0,0,0)",
                            plot_bgcolor="rgba(0,0,0,0)", height=350)
        st.plotly_chart(fig3, use_container_width=True)
