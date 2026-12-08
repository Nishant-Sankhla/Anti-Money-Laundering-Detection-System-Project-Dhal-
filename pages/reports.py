"""Reporting Center — generate AML/fraud/case/network reports and export
them as CSV, Excel or PDF, with a full history of every report generated."""

import pandas as pd
import streamlit as st

from core import ui, auth, db, reports as rpt

ui.guard("generate_report", "Reporting Center")
ui.page_header("Reporting Center", "Generate and export compliance reports across every module.")

user = auth.current_user()


def _dataset_for(report_type: str) -> tuple[pd.DataFrame, list[str]]:
    if report_type == "AML Summary Report":
        df = pd.DataFrame([dict(r) for r in db.query(
            "SELECT account_id, risk_level, risk_score, status AS account_status FROM accounts ORDER BY risk_score DESC")])
        lines = [f"{len(df)} accounts assessed.", f"{(df['risk_level'].isin(['HIGH','CRITICAL'])).sum()} rated HIGH/CRITICAL risk."]
        return df, lines
    if report_type == "Fraud Investigation Report":
        df = pd.DataFrame([dict(r) for r in db.query(
            "SELECT case_id, title, account_id, status, priority, investigator, decision, created_at FROM cases ORDER BY created_at DESC")])
        lines = [f"{len(df)} cases on record.", f"{(df['decision']=='Confirmed Fraud').sum() if not df.empty else 0} confirmed fraud outcomes."]
        return df, lines
    if report_type == "Customer Risk Report":
        df = pd.DataFrame([dict(r) for r in db.query(
            "SELECT customer_id, full_name, kyc_status, risk_level, risk_score, segment, country FROM customers ORDER BY risk_score DESC")])
        lines = [f"{len(df)} customers.", f"{(df['risk_level'].isin(['HIGH','CRITICAL'])).sum() if not df.empty else 0} high/critical risk."]
        return df, lines
    if report_type == "Transaction Report":
        df = pd.DataFrame([dict(r) for r in db.query(
            "SELECT tx_id, sender, receiver, amount, tx_type, ts, is_flagged, scenario FROM transactions ORDER BY ts DESC")])
        lines = [f"{len(df)} transactions.", f"{(df['is_flagged']==1).sum() if not df.empty else 0} flagged as suspicious."]
        return df, lines
    if report_type == "Alert Report":
        df = pd.DataFrame([dict(r) for r in db.query(
            "SELECT alert_id, account_id, alert_type, severity, status, risk_score, created_at, assigned_to FROM alerts ORDER BY created_at DESC")])
        lines = [f"{len(df)} alerts.", f"{(df['severity']=='CRITICAL').sum() if not df.empty else 0} critical severity."]
        return df, lines
    if report_type == "Case Report":
        df = pd.DataFrame([dict(r) for r in db.query(
            "SELECT case_id, title, status, priority, investigator, decision, created_at, due_date FROM cases ORDER BY created_at DESC")])
        lines = [f"{len(df)} cases.", f"{(df['status'].isin(['RESOLVED','CLOSED'])).sum() if not df.empty else 0} closed/resolved."]
        return df, lines
    if report_type == "Network Analysis Report":
        from core import network_intel as ni
        all_tx, G, _, _ = ui.get_engine_context()
        summary = ni.graph_summary(G)
        df = pd.DataFrame([summary])
        lines = [f"{summary['nodes']} accounts, {summary['edges']} transaction links.",
                 f"{summary['cycles']} circular flow patterns detected across {summary['cycle_accounts']} accounts.",
                 f"{summary['clusters']} suspicious clusters (largest: {summary['largest_cluster']} accounts)."]
        return df, lines
    # Executive Summary
    total_tx = db.query_one("SELECT COUNT(*) c FROM transactions")["c"]
    open_cases = db.query_one("SELECT COUNT(*) c FROM cases WHERE status NOT IN ('RESOLVED','CLOSED')")["c"]
    critical_alerts = db.query_one("SELECT COUNT(*) c FROM alerts WHERE severity='CRITICAL'")["c"]
    df = pd.DataFrame([{"metric": "Total Transactions", "value": total_tx},
                        {"metric": "Open Cases", "value": open_cases},
                        {"metric": "Critical Alerts", "value": critical_alerts}])
    lines = [f"{total_tx:,} transactions processed.", f"{open_cases} cases currently open.", f"{critical_alerts} critical alerts outstanding."]
    return df, lines


c1, c2 = st.columns([2, 1])
with c1:
    report_type = st.selectbox("Report type", rpt.REPORT_TYPES)
with c2:
    st.write("")
    generate = st.button(":material/description: Generate Report", type="primary", use_container_width=True)

if generate:
    df, summary_lines = _dataset_for(report_type)
    filters = {"report_type": report_type}
    report_id = rpt.log_report(report_type, user["username"], filters, "; ".join(summary_lines))
    st.session_state["last_report"] = {"id": report_id, "type": report_type, "df": df, "summary": summary_lines}
    st.success(f"Report {report_id} generated.")

if "last_report" in st.session_state:
    r = st.session_state["last_report"]
    st.markdown(f"### {r['type']} — {r['id']}")
    for line in r["summary"]:
        st.write(f"• {line}")
    if not r["df"].empty:
        st.dataframe(r["df"].head(200), use_container_width=True, hide_index=True)

        dl1, dl2, dl3 = st.columns(3)
        with dl1:
            st.download_button(":material/download: Download CSV", rpt.df_to_csv_bytes(r["df"]),
                               file_name=f"{r['id']}.csv", mime="text/csv", use_container_width=True)
        with dl2:
            st.download_button(":material/download: Download Excel", rpt.df_to_excel_bytes(r["df"], r["type"]),
                               file_name=f"{r['id']}.xlsx",
                               mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                               use_container_width=True)
        with dl3:
            pdf_bytes = rpt.build_pdf_report(r["type"], r["id"], user["username"], {}, r["summary"], r["df"])
            st.download_button(":material/picture_as_pdf: Download PDF", pdf_bytes,
                               file_name=f"{r['id']}.pdf", mime="application/pdf", use_container_width=True)
    else:
        ui.empty_state("No data available for this report yet.")

st.markdown("---")
st.markdown('<p class="section-title">Report History</p>', unsafe_allow_html=True)
history = rpt.report_history(50)
if history:
    hdf = pd.DataFrame([dict(h) for h in history])[["report_id", "report_type", "generated_by", "generated_at", "summary"]]
    st.dataframe(hdf, use_container_width=True, hide_index=True)
else:
    ui.empty_state("No reports generated yet.")
