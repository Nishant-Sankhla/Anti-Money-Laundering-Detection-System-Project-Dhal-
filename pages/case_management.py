"""Case Management + Fraud Investigation Workspace — create, assign,
investigate and finalize AML cases end to end."""

import json
import pandas as pd
import streamlit as st

from core import ui, auth, db, profile
from core.audit import log_action
from core import notifications as notif

ui.guard("investigate", "Case Management")
ui.hero_banner(
    eyebrow="FRAUD INVESTIGATION WORKSPACE",
    title="Case Management",
    subtitle="Notes, evidence, network context, timeline and final decisions — in one workspace.",
)

user = auth.current_user()
role = user["role"]
all_tx, G, pagerank, model = ui.get_engine_context()

CASE_STATUSES = ["OPEN", "INVESTIGATING", "ESCALATED", "PENDING REVIEW", "RESOLVED", "CLOSED"]
DECISIONS = ["Suspicious Activity", "Confirmed Fraud", "False Positive", "Insufficient Evidence"]
INVESTIGATORS = ["analyst", "investigator", "manager"]

# ---------------------------------------------------------------------------
# Create case
# ---------------------------------------------------------------------------

if auth.has_permission(role, "create_case"):
    prefill = st.session_state.pop("prefill_case", None)
    with st.expander(":material/add_circle: Create New Case", expanded=bool(prefill)):
        with st.form("create_case_form"):
            title = st.text_input("Case title", value=(prefill or {}).get("title", ""))
            c1, c2 = st.columns(2)
            with c1:
                account_id = st.text_input("Account ID", value=(prefill or {}).get("account_id", ""))
                case_type = st.selectbox("Case type", ["AML Investigation", "Fraud Investigation", "Sanctions Review", "KYC Escalation"])
            with c2:
                customer_id = st.text_input("Customer ID", value=(prefill or {}).get("customer_id", ""))
                priority = st.selectbox("Priority", ["LOW", "MEDIUM", "HIGH", "CRITICAL"],
                                        index=["LOW", "MEDIUM", "HIGH", "CRITICAL"].index((prefill or {}).get("priority", "MEDIUM")) if (prefill or {}).get("priority") in ["LOW","MEDIUM","HIGH","CRITICAL"] else 1)
            investigator = st.selectbox("Assign investigator", INVESTIGATORS)
            due_date = st.date_input("Due date")
            submitted = st.form_submit_button("Create Case", type="primary")

        if submitted:
            if not title or not account_id:
                st.error("Case title and Account ID are required.")
            else:
                row = db.query_one("SELECT COUNT(*) c FROM cases")
                case_id = f"CASE-{3000 + row['c'] + 1}"
                risk_score = (prefill or {}).get("risk_score", 0)
                db.execute(
                    """INSERT INTO cases (case_id, title, customer_id, account_id, alert_id, risk_score, case_type, priority,
                                           investigator, created_at, due_date, status)
                       VALUES (?, ?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, 'OPEN')""",
                    (case_id, title, customer_id, account_id, risk_score, case_type, priority,
                     investigator, db.now_iso(), due_date.isoformat()),
                )
                db.execute("INSERT INTO case_timeline (case_id, event, ts) VALUES (?, ?, ?)",
                           (case_id, f"Case created by {user['username']}", db.now_iso()))
                db.execute("INSERT INTO case_timeline (case_id, event, ts) VALUES (?, ?, ?)",
                           (case_id, f"Assigned to {investigator}", db.now_iso()))
                log_action(user["username"], "CASE_CREATED", "case", case_id, None, title)
                notif.notify(f"Case {case_id} assigned to you", "CASE_ASSIGNED", username=investigator)
                st.success(f"Case {case_id} created and assigned to {investigator}.")
                st.rerun()


# ---------------------------------------------------------------------------
# Investigation workspace
# ---------------------------------------------------------------------------

def render_case_detail(case, key_prefix):
    can_update = auth.has_permission(role, "update_case_status")
    can_escalate = auth.has_permission(role, "escalate_case")
    can_close = auth.has_permission(role, "close_case")
    can_decide = auth.has_permission(role, "final_decision")

    st.markdown(f"#### {case['case_id']} — {case['title']}")
    top = st.columns(4)
    top[0].markdown(ui.risk_badge(case["priority"]), unsafe_allow_html=True)
    top[1].markdown(ui.status_badge(case["status"]), unsafe_allow_html=True)
    top[2].write(f"Investigator: **{case['investigator'] or 'Unassigned'}**")
    top[3].write(f"Due: **{case['due_date'] or '—'}**")

    prof = profile.account_profile(case["account_id"], all_tx, G, pagerank, model) if case["account_id"] else None

    tabs = st.tabs([":material/summarize: Summary", ":material/receipt_long: Transactions",
                    ":material/hub: Network", ":material/note_add: Notes", ":material/upload_file: Evidence",
                    ":material/history: Timeline", ":material/gavel: Decision"])

    with tabs[0]:
        s1, s2 = st.columns(2)
        with s1:
            st.write(f"Customer: **{case['customer_id'] or '—'}**")
            st.write(f"Account: **{case['account_id'] or '—'}**")
            st.write(f"Linked Alert: **{case['alert_id'] or '—'}**")
            st.write(f"Case type: **{case['case_type']}**")
            st.write(f"Risk score: **{case['risk_score']:.0f}**")
        with s2:
            st.markdown('<p class="section-title">Detection Reason</p>', unsafe_allow_html=True)
            if prof:
                for r in prof["risk"]["reasons"]:
                    st.markdown(f'<div class="reason-chip">{r}</div>', unsafe_allow_html=True)
            else:
                st.caption("No linked account profile.")
        if prof and prof["customer"]:
            st.markdown('<p class="section-title">Customer Profile</p>', unsafe_allow_html=True)
            st.write(f"{prof['customer']['full_name']} · KYC: {prof['customer']['kyc_status']} · "
                    f"{ui.risk_badge(prof['customer']['risk_level'])}", unsafe_allow_html=True)

        if can_update:
            st.markdown('<p class="section-title">Update Status</p>', unsafe_allow_html=True)
            uc1, uc2 = st.columns([2, 1])
            with uc1:
                new_status = st.selectbox("Status", CASE_STATUSES, index=CASE_STATUSES.index(case["status"]) if case["status"] in CASE_STATUSES else 0, key=f"{key_prefix}_status")
            with uc2:
                if st.button("Save Status", key=f"{key_prefix}_savestatus", use_container_width=True):
                    if new_status in ("CLOSED",) and not can_close:
                        st.error("Only Admin / AML Manager can close a case.")
                    else:
                        db.execute("UPDATE cases SET status = ? WHERE case_id = ?", (new_status, case["case_id"]))
                        db.execute("INSERT INTO case_timeline (case_id, event, ts) VALUES (?, ?, ?)",
                                   (case["case_id"], f"Status changed from {case['status']} to {new_status} by {user['username']}", db.now_iso()))
                        log_action(user["username"], "CASE_STATUS_CHANGED", "case", case["case_id"], case["status"], new_status)
                        st.success("Status updated.")
                        st.rerun()

            rc1, rc2, rc3 = st.columns(3)
            with rc1:
                if can_escalate and st.button(":material/priority_high: Escalate", key=f"{key_prefix}_esc", use_container_width=True):
                    db.execute("UPDATE cases SET status = 'ESCALATED' WHERE case_id = ?", (case["case_id"],))
                    db.execute("INSERT INTO case_timeline (case_id, event, ts) VALUES (?, ?, ?)",
                               (case["case_id"], f"Escalated by {user['username']}", db.now_iso()))
                    log_action(user["username"], "CASE_ESCALATED", "case", case["case_id"], case["status"], "ESCALATED")
                    st.rerun()
            with rc2:
                reassign_to = st.selectbox("Reassign to", INVESTIGATORS, key=f"{key_prefix}_reassign", label_visibility="collapsed")
            with rc3:
                if auth.has_permission(role, "assign_case") and st.button(":material/person_add: Reassign", key=f"{key_prefix}_doreassign", use_container_width=True):
                    db.execute("UPDATE cases SET investigator = ? WHERE case_id = ?", (reassign_to, case["case_id"]))
                    db.execute("INSERT INTO case_timeline (case_id, event, ts) VALUES (?, ?, ?)",
                               (case["case_id"], f"Reassigned from {case['investigator']} to {reassign_to}", db.now_iso()))
                    log_action(user["username"], "CASE_REASSIGNED", "case", case["case_id"], case["investigator"], reassign_to)
                    notif.notify(f"Case {case['case_id']} reassigned to you", "CASE_ASSIGNED", username=reassign_to)
                    st.rerun()

    with tabs[1]:
        if prof is not None and not prof["tx_df"].empty:
            st.dataframe(prof["tx_df"].sort_values("ts", ascending=False), use_container_width=True, hide_index=True)
        else:
            ui.empty_state("No transaction history linked to this case's account.")

    with tabs[2]:
        if prof is not None:
            st.markdown('<p class="section-title">NetworkX Summary</p>', unsafe_allow_html=True)
            st.write(f"Connected accounts: **{prof['network']['neighbors']}**")
            st.write(f"Circular flow detected: **{'Yes' if prof['network']['in_cycle'] else 'No'}**")
            st.write("Incoming from:", ", ".join(prof["network"]["related_senders"][:15]) or "None")
            st.write("Outgoing to:", ", ".join(prof["network"]["related_receivers"][:15]) or "None")
            st.caption("For the interactive graph, open Network Intelligence → Transaction Network.")
            st.markdown("<br>", unsafe_allow_html=True)
            ui.render_neo4j_account_panel(case["account_id"])
        else:
            ui.empty_state("No network data available.")

    with tabs[3]:
        notes = db.query("SELECT * FROM case_notes WHERE case_id = ? ORDER BY created_at DESC", (case["case_id"],))
        for n in notes:
            st.markdown(f'<div class="aml-card"><b>{n["author"]}</b> · <span style="color:var(--text-muted);font-size:0.75rem">{ui.fmt_dt(n["created_at"])}</span><br>{n["note"]}</div>', unsafe_allow_html=True)
        if not notes:
            st.caption("No investigation notes yet.")
        if auth.has_permission(role, "add_note"):
            note_text = st.text_area("Add investigation note", key=f"{key_prefix}_note")
            if st.button("Add Note", key=f"{key_prefix}_addnote") and note_text.strip():
                db.execute("INSERT INTO case_notes (case_id, author, note, created_at) VALUES (?, ?, ?, ?)",
                           (case["case_id"], user["username"], note_text.strip(), db.now_iso()))
                db.execute("INSERT INTO case_timeline (case_id, event, ts) VALUES (?, ?, ?)",
                           (case["case_id"], f"Note added by {user['username']}", db.now_iso()))
                log_action(user["username"], "CASE_NOTE_ADDED", "case", case["case_id"], None, note_text[:80])
                st.rerun()

    with tabs[4]:
        evidence = db.query("SELECT id, filename, content_type, uploaded_by, uploaded_at FROM case_evidence WHERE case_id = ? ORDER BY uploaded_at DESC", (case["case_id"],))
        for e in evidence:
            st.write(f":material/description: **{e['filename']}** — uploaded by {e['uploaded_by']} on {ui.fmt_dt(e['uploaded_at'])}")
        if not evidence:
            st.caption("No evidence uploaded yet.")
        if auth.has_permission(role, "upload_evidence"):
            up = st.file_uploader("Upload supporting evidence", key=f"{key_prefix}_upload")
            if up is not None and st.button("Attach File", key=f"{key_prefix}_attach"):
                db.execute(
                    "INSERT INTO case_evidence (case_id, filename, content, content_type, uploaded_by, uploaded_at) VALUES (?, ?, ?, ?, ?, ?)",
                    (case["case_id"], up.name, up.getvalue(), up.type, user["username"], db.now_iso()),
                )
                db.execute("INSERT INTO case_timeline (case_id, event, ts) VALUES (?, ?, ?)",
                           (case["case_id"], f"Evidence '{up.name}' uploaded by {user['username']}", db.now_iso()))
                log_action(user["username"], "EVIDENCE_UPLOADED", "case", case["case_id"], None, up.name)
                st.success("Evidence attached.")
                st.rerun()

    with tabs[5]:
        events = db.query("SELECT * FROM case_timeline WHERE case_id = ? ORDER BY ts ASC", (case["case_id"],))
        for ev in events:
            st.markdown(f'<div class="timeline-item"><span class="ts">{ui.fmt_dt(ev["ts"])}</span> — {ev["event"]}</div>', unsafe_allow_html=True)
        if not events:
            st.caption("No timeline events recorded.")

    with tabs[6]:
        if case["decision"]:
            st.info(f"Final decision already recorded: **{case['decision']}** by {case['decided_by']} on {ui.fmt_dt(case['decided_at'])}")
        if can_decide and not case["decision"]:
            decision = st.selectbox("Final decision", DECISIONS, key=f"{key_prefix}_decision")
            confirm = st.checkbox("I confirm this decision is final and based on reviewed evidence.", key=f"{key_prefix}_confirm")
            if st.button(":material/gavel: Finalize Decision", type="primary", key=f"{key_prefix}_finalize", disabled=not confirm):
                new_status = "CLOSED" if decision in ("False Positive", "Insufficient Evidence") else "RESOLVED"
                db.execute("UPDATE cases SET decision = ?, decided_at = ?, decided_by = ?, status = ? WHERE case_id = ?",
                           (decision, db.now_iso(), user["username"], new_status, case["case_id"]))
                db.execute("INSERT INTO case_timeline (case_id, event, ts) VALUES (?, ?, ?)",
                           (case["case_id"], f"Final decision recorded: {decision} by {user['username']}", db.now_iso()))
                log_action(user["username"], "CASE_DECISION", "case", case["case_id"], None, decision)
                notif.notify(f"Case {case['case_id']} completed: {decision}", "INVESTIGATION_COMPLETED", role=auth.ROLE_MANAGER)
                st.success("Decision recorded.")
                st.rerun()
        elif not can_decide:
            st.caption("You do not have permission to record a final decision on this case.")


def render_case_list(rows, key_prefix):
    """Renders a lightweight table straight from the DB rows (no risk-engine
    work), then builds the full Investigation Workspace for exactly one
    case at a time. An expander-per-case would look similar but would call
    profile.account_profile() — rule evaluation, behavioral/ML scoring and a
    full network-graph pass — for every case in the list on every page load,
    whether or not that case is actually being looked at."""
    if not rows:
        ui.empty_state("No cases in this view.")
        return

    table_rows = [{
        "Case ID": c["case_id"], "Title": c["title"], "Status": c["status"],
        "Priority": c["priority"], "Investigator": c["investigator"] or "Unassigned",
        "Risk": c["risk_score"], "Created": ui.fmt_dt(c["created_at"]),
        "Decision": c["decision"] or "—",
    } for c in rows]
    st.dataframe(table_rows, use_container_width=True, hide_index=True)

    options = {f"{c['case_id']} — {c['title']}": c for c in rows}
    picked = st.selectbox("Open a case", list(options.keys()), key=f"{key_prefix}_pick")
    case = options[picked]
    with st.container(border=True):
        render_case_detail(case, f"{key_prefix}_{case['case_id']}")


# ---------------------------------------------------------------------------
# Tabs
# ---------------------------------------------------------------------------

base_sql = "SELECT * FROM cases WHERE 1=1"
base_params = []
if role == auth.ROLE_INVESTIGATOR:
    base_sql += " AND investigator = ?"
    base_params.append(user["username"])

tab_mine, tab_all, tab_esc, tab_closed = st.tabs([
    ":material/person: My Cases", ":material/folder_open: All Cases",
    ":material/priority_high: Escalated", ":material/task_alt: Closed",
])

with tab_mine:
    rows = db.query(base_sql + " AND investigator = ? ORDER BY created_at DESC", tuple(base_params + [user["username"]]))
    render_case_list(rows, "mine")

with tab_all:
    rows = db.query(base_sql + " ORDER BY created_at DESC", tuple(base_params))
    render_case_list(rows, "all")

with tab_esc:
    rows = db.query(base_sql + " AND status = 'ESCALATED' ORDER BY created_at DESC", tuple(base_params))
    render_case_list(rows, "esc")

with tab_closed:
    rows = db.query(base_sql + " AND status IN ('RESOLVED','CLOSED') ORDER BY created_at DESC", tuple(base_params))
    render_case_list(rows, "closed")
