"""Word (.docx) export. Built from the stored report content only (the same sections as the Markdown file), so every figure
is the engine value already resolved into the report; nothing is computed or edited here."""
from __future__ import annotations

import io
from typing import Any

from docx import Document
from docx.shared import Pt, RGBColor

from app.exports.context import DRAFT_NOTICE, UNVERIFIED_NOTE

FOOTER = ("All financial figures are results of the deterministic financial engine or accepted model inputs; estimates imported from "
          "POC 4 or proposed by AI count only once accepted by a user.")


def _cell_text(cell: Any) -> str:
    return str(cell["display"]) if isinstance(cell, dict) else str(cell)


def _table(doc: Any, columns: list[str], rows: list[list[str]]) -> None:
    table = doc.add_table(rows=1, cols=len(columns), style="Light Grid Accent 1")
    for i, c in enumerate(columns):
        table.rows[0].cells[i].text = c
    for row in rows:
        cells = table.add_row().cells
        for i, c in enumerate(row):
            cells[i].text = c


def _review_section(doc: Any, review: dict) -> None:
    """The same review checklist, pending proposals and delivery notice the report page shows, as read from the database."""
    doc.add_heading("Review status", level=1)
    doc.add_paragraph(review["delivery_notice"])
    doc.add_paragraph().add_run("Review stages").bold = True
    _table(doc, ["Stage", "Owner", "State", "Detail"], [[st["label"], st["owner_role"], st["state"].title(), st["detail"]] for st in review["stages"]])
    p = review["pending"]
    doc.add_paragraph().add_run("Proposals waiting for a decision").bold = True
    _table(doc, ["Cost items", "Benefit items", "Assumptions", "Risks", "Scenarios"],
           [[str(p["cost_items"]), str(p["benefit_items"]), str(p["assumptions"]), str(p["risks"]), str(p["scenarios"])]])
    a = review["authority"]
    doc.add_paragraph().add_run("Sign-off").bold = True
    signed = review.get("approval")
    if signed:
        doc.add_paragraph(f"Approved by {signed['approver_name']} on {str(signed['decided_at'])[:10]}." + (f" Comment: {signed['comment']}" if signed.get("comment") else ""))
    doc.add_paragraph(a["reason"])
    doc.add_paragraph(f"Authentication: {a['authentication']} - Individual identity verified: {'yes' if a['individual_identity_verified'] else 'no'}")


def build_document(content: dict, *, final: bool = False, review: dict | None = None) -> bytes:
    doc = Document()
    doc.add_heading(content["title"], level=0)
    approval = (review or {}).get("approval") if final else None
    p = doc.add_paragraph()
    if approval:
        run = p.add_run(f"APPROVED by {approval['approver_name']} on {str(approval['decided_at'])[:10]}. {UNVERIFIED_NOTE}")
        run.bold = True
        run.font.color.rgb = RGBColor(0x1F, 0x6B, 0x3A)
    else:
        run = p.add_run(DRAFT_NOTICE)
        run.bold = True
        run.font.color.rgb = RGBColor(0xB4, 0x23, 0x18)
    meta = doc.add_paragraph(f"Business case report v{content['report_version']} - generated {content['generated_at']} - "
                             f"currency {content['case']['currency']} - analysis {content['analysis']['id']}")
    meta.runs[0].italic = True
    for s in content["sections"]:
        doc.add_heading(s["title"], level=1)
        for text in s["paragraphs"]:
            doc.add_paragraph(text)
        for text in s["bullets"]:
            doc.add_paragraph(text, style="List Bullet")
        for t in s["tables"]:
            doc.add_paragraph().add_run(t["title"]).bold = True
            cols = t["columns"]
            table = doc.add_table(rows=1, cols=len(cols), style="Light Grid Accent 1")
            for i, c in enumerate(cols):
                table.rows[0].cells[i].text = str(c)
            for row in t["rows"]:
                cells = table.add_row().cells
                for i, c in enumerate(row):
                    cells[i].text = _cell_text(c)
            for row in table.rows:
                for cell in row.cells:
                    for par in cell.paragraphs:
                        for r in par.runs:
                            r.font.size = Pt(9)
    if review:
        _review_section(doc, review)
    note = doc.add_paragraph(FOOTER)
    note.runs[0].italic = True
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
