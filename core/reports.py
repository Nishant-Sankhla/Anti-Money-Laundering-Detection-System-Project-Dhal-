"""Report Center: builds exportable CSV / Excel / PDF reports and keeps a
log of every report generated (who, when, with which filters)."""

import io
import json
import pandas as pd
from fpdf import FPDF

from core import db

REPORT_TYPES = [
    "AML Summary Report", "Fraud Investigation Report", "Customer Risk Report",
    "Transaction Report", "Alert Report", "Case Report",
    "Network Analysis Report", "Executive Summary",
]


def _next_report_id() -> str:
    row = db.query_one("SELECT COUNT(*) AS c FROM reports")
    return f"RPT-{9000 + (row['c'] if row else 0) + 1}"


def log_report(report_type: str, generated_by: str, filters: dict, summary: str) -> str:
    report_id = _next_report_id()
    db.execute(
        "INSERT INTO reports (report_id, report_type, generated_by, generated_at, filters, summary) VALUES (?, ?, ?, ?, ?, ?)",
        (report_id, report_type, generated_by, db.now_iso(), json.dumps(filters or {}), summary),
    )
    return report_id


def report_history(limit: int = 100):
    return db.query("SELECT * FROM reports ORDER BY generated_at DESC LIMIT ?", (limit,))


def df_to_csv_bytes(df: pd.DataFrame) -> bytes:
    return df.to_csv(index=False).encode("utf-8")


def df_to_excel_bytes(df: pd.DataFrame, sheet_name: str = "Report") -> bytes:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        df.to_excel(writer, index=False, sheet_name=sheet_name[:31] or "Report")
    return buf.getvalue()


def build_pdf_report(title: str, report_id: str, generated_by: str, filters: dict,
                      summary_lines: list[str], findings_df: pd.DataFrame = None) -> bytes:
    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()

    pdf.set_font("Helvetica", "B", 16)
    pdf.cell(0, 10, "AML Intelligence Platform", ln=True)
    pdf.set_font("Helvetica", "", 10)
    pdf.set_text_color(100, 100, 100)
    pdf.cell(0, 6, "DEMO / SIMULATED DATA — for evaluation purposes only", ln=True)
    pdf.set_text_color(0, 0, 0)
    pdf.ln(4)

    pdf.set_font("Helvetica", "B", 13)
    pdf.cell(0, 8, title, ln=True)
    pdf.set_font("Helvetica", "", 9)
    pdf.cell(0, 6, f"Report ID: {report_id}    Generated: {db.now_iso()}    By: {generated_by}", ln=True)
    if filters:
        filt_str = ", ".join(f"{k}={v}" for k, v in filters.items() if v not in (None, "", []))
        if filt_str:
            pdf.multi_cell(0, 6, f"Filters: {filt_str}")
    pdf.ln(3)

    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(0, 7, "Summary", ln=True)
    pdf.set_font("Helvetica", "", 10)
    for line in summary_lines:
        pdf.multi_cell(0, 6, line)
    pdf.ln(3)

    if findings_df is not None and not findings_df.empty:
        pdf.set_font("Helvetica", "B", 11)
        pdf.cell(0, 7, "Findings", ln=True)
        pdf.set_font("Helvetica", "B", 8)
        cols = list(findings_df.columns)[:6]
        col_w = 190 / max(len(cols), 1)
        for c in cols:
            pdf.cell(col_w, 7, str(c)[:22], border=1)
        pdf.ln()
        pdf.set_font("Helvetica", "", 8)
        for _, row in findings_df.head(40).iterrows():
            for c in cols:
                pdf.cell(col_w, 6, str(row[c])[:22], border=1)
            pdf.ln()

    pdf.ln(6)
    pdf.set_font("Helvetica", "I", 8)
    pdf.set_text_color(130, 130, 130)
    pdf.multi_cell(0, 5, "This report is generated from simulated demonstration data and AI-assisted analytics. "
                          "It is decision support only and requires human compliance review before any regulatory action.")

    out = pdf.output()
    return bytes(out)
