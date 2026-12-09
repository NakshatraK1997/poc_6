"""PowerPoint and Excel exports: structure, traceability, no invented figures, formula reconciliation against the Python engine."""
from __future__ import annotations

import io
import json
import re
from decimal import Decimal

import pytest
from openpyxl import load_workbook
from pptx import Presentation
from sqlalchemy import text

from app.exports import engine_input
from app.finance import analyse
from app.finance.hashing import input_hash
from tests.agents.helpers import builder_out, url
from tests.agents.test_agent_runs import analysed_case
from tests.final.xl_eval import XlErr, evaluate

pytestmark = pytest.mark.db


def _report(client, fake_llm, formats=("json", "md", "pptx", "xlsx")):
    case, vol, analysis = analysed_case(client, fake_llm)
    fake_llm.script("output_builder", builder_out)
    r = client.post(url(case["id"], "/reports"), json={"formats": list(formats)})
    assert r.status_code == 202, r.text
    rep = client.get(f"/api/reports/{r.json()['id']}").json()
    assert rep["status"] == "draft", rep.get("error")
    return case, analysis, rep


def _download(client, rid, fmt):
    r = client.get(f"/api/reports/{rid}/download", params={"format": fmt})
    assert r.status_code == 200, r.text
    return r


@pytest.fixture()
def built(client, fake_llm):
    case, analysis, rep = _report(client, fake_llm)
    return client, case, analysis, rep


# ------------------------------------------------------------------ request / download plumbing
def test_office_formats_are_available_on_request_and_have_correct_media_types(built):
    client, case, analysis, rep = built
    assert set(rep["formats_generated"]) == {"json", "md", "pptx", "xlsx"}
    p = _download(client, rep["id"], "pptx")
    x = _download(client, rep["id"], "xlsx")
    assert p.headers["content-type"].startswith("application/vnd.openxmlformats-officedocument.presentationml.presentation")
    assert x.headers["content-type"].startswith("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    assert 'attachment; filename="business-case-report-v1.pptx"' == p.headers["content-disposition"]
    assert p.content[:2] == b"PK" and x.content[:2] == b"PK"  # OOXML zip containers


def test_word_export_is_a_draft_docx_with_the_report_sections(client, fake_llm):
    import io

    from docx import Document

    case, analysis, rep = _report(client, fake_llm, formats=("md", "docx"))
    assert set(rep["formats_generated"]) == {"md", "docx"}
    d = _download(client, rep["id"], "docx")
    assert d.headers["content-type"].startswith("application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    assert d.headers["content-disposition"] == 'attachment; filename="business-case-report-v1.docx"'
    doc = Document(io.BytesIO(d.content))
    text = " ".join(p.text for p in doc.paragraphs)
    assert "DRAFT" in text and "Not approved for client delivery" in text
    assert doc.tables, "report tables are exported"
    assert "Review status" in text and "Sign-off" in text and "not verified" in text


def test_default_formats_do_not_include_office_files_and_ungenerated_format_is_refused(client, fake_llm):
    case, vol, analysis = analysed_case(client, fake_llm)
    fake_llm.script("output_builder", builder_out)
    rid = client.post(url(case["id"], "/reports"), json={}).json()["id"]
    assert client.get(f"/api/reports/{rid}").json()["formats_generated"] == ["json", "md"]
    r = client.get(f"/api/reports/{rid}/download", params={"format": "pptx"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "format_not_generated"
    assert client.get(f"/api/reports/{rid}/download", params={"format": "docx"}).status_code == 422


# ------------------------------------------------------------------ PowerPoint
def _deck(built):
    client, case, analysis, rep = built
    return Presentation(io.BytesIO(_download(client, rep["id"], "pptx").content))


def _texts(prs) -> list[str]:
    out = []
    for slide in prs.slides:
        for sh in slide.shapes:
            if sh.has_text_frame:
                out.append(sh.text_frame.text)
            if getattr(sh, "has_table", False) and sh.has_table:
                out += [c.text for row in sh.table.rows for c in row.cells]
    return out


def _slide_titles(prs) -> list[str]:
    return [next((sh.text_frame.text for sh in s.shapes if sh.has_text_frame and sh.text_frame.text.strip()), "") for s in prs.slides]


def test_deck_contains_every_required_section(built):
    prs = _deck(built)
    titles = " | ".join(_slide_titles(prs))
    for needed in ("Executive summary", "Business problem", "Proposed AI solution", "Implementation approach", "Cost breakdown", "Expected benefits",
                   "ROI, NPV and payback", "Best, expected and worst scenarios", "Risks", "Key assumptions", "Sources, evidence", "Recommendations", "Approval requirements"):
        assert needed in titles, needed
    assert len(prs.slides) >= 14


def test_every_money_and_percentage_figure_in_the_deck_comes_from_stored_results(built):
    client, case, analysis, rep = built
    prs = _deck(built)
    content = rep["content"]
    allowed: set[str] = set()
    for s in content["sections"]:
        for t in s["tables"]:
            for row in t["rows"]:
                for c in row:
                    allowed.update(re.findall(r"[\d][\d,]*\.?\d*", c["display"] if isinstance(c, dict) else str(c)))
        allowed.update(re.findall(r"[\d][\d,]*\.?\d*", " ".join([*s["paragraphs"], *s["bullets"]])))
    with_db = client.app_.state.session_factory()
    try:
        rows = with_db.execute(text("select net_benefit_low, net_benefit_high from poc6.sensitivity_results where analysis_id = :a"), {"a": analysis["id"]}).all()
    finally:
        with_db.close()
    for lo, hi in rows:
        allowed.update(re.findall(r"[\d][\d,]*\.?\d*", f"{lo:,.2f} {hi:,.2f}"))
    bad = []
    for t in _texts(prs):
        for m in re.findall(r"(?:EUR|\$|€)\s?[\d,]+\.?\d*|[\d,]+\.\d+%?|\d+\.\d%", t):
            num = re.findall(r"[\d][\d,]*\.?\d*", m)[0]
            if num not in allowed and num.replace(",", "") not in {a.replace(",", "") for a in allowed}:
                bad.append((m, t[:60]))
    assert not bad, f"figures on slides that are not in the stored report: {bad[:5]}"


def test_deck_shows_the_draft_tag_on_the_title_slide_only(built):
    slides = list(_deck(built).slides)
    first = "\n".join(sh.text_frame.text for sh in slides[0].shapes if sh.has_text_frame)
    assert "DRAFT" in first
    for n, slide in enumerate(slides[1:], start=2):
        text = "\n".join(sh.text_frame.text for sh in slide.shapes if sh.has_text_frame)
        assert "DRAFT" not in text and "APPROVED" not in text, f"slide {n} repeats the status tag"


def test_deck_is_marked_draft_unapproved_and_cites_its_source(built):
    prs = _deck(built)
    all_text = "\n".join(_texts(prs))
    assert "DRAFT" in all_text and "Not approved for client delivery" in all_text
    assert "NOT RECORDED" in all_text and "Final sign-off before client delivery" in all_text
    assert "analysis" in all_text and "engine 1.0.0" in all_text
    assert "Client finance validation of baseline figures" in all_text


def test_deck_charts_use_stored_cash_flow_values(built):
    client, case, analysis, rep = built
    prs = _deck(built)
    charts = [sh.chart for s in prs.slides for sh in s.shapes if getattr(sh, "has_chart", False) and sh.has_chart]
    assert len(charts) >= 3
    line = next(c for c in charts if len(list(c.plots[0].categories)) > 12)
    with client.app_.state.session_factory() as s:
        stored = s.execute(text("select cp.cumulative_net from poc6.cashflow_periods cp join poc6.scenario_results sr on sr.id = cp.scenario_result_id "
                                "where sr.analysis_id = :a and sr.scenario_kind = 'expected' order by cp.period_index"), {"a": analysis["id"]}).scalars().all()
    values = list(line.plots[0].series[0].values)
    assert len(values) == len(stored) and all(abs(v - float(d)) < 0.006 for v, d in zip(values, stored))


# ------------------------------------------------------------------ Excel
def _wb(built, data_only=False):
    client, case, analysis, rep = built
    return load_workbook(io.BytesIO(_download(client, rep["id"], "xlsx").content), data_only=data_only)


def test_workbook_sheets_and_input_cell_styling(built):
    wb = _wb(built)
    assert wb.sheetnames[:4] == ["Summary", "Inputs", "Costs", "Benefits"]
    for name in ("M_Worst", "M_Expected", "M_Best", "CashFlow", "Scenarios", "Sensitivity", "Reconciliation", "Sources"):
        assert name in wb.sheetnames, name
    costs = wb["Costs"]
    assert costs["E5"].font.color.rgb.endswith("0000FF") and costs["E5"].fill.fgColor.rgb.endswith("FFF2CC")  # input cells are blue on yellow
    assert wb["Inputs"]["B5"].font.color.rgb.endswith("0000FF")
    formulas = sum(1 for ws in wb.worksheets for row in ws.iter_rows() for c in row if isinstance(c.value, str) and c.value.startswith("="))
    assert formulas > 1000  # live formulas, not pasted values
    assert wb["Summary"]["B6"].value.startswith("=M_Expected!")
    assert "Sensitivity" in wb.sheetnames and "NOT recalculated" in wb["Sensitivity"]["A2"].value


def test_workbook_is_reconciled_with_the_python_engine_by_an_independent_formula_evaluator(built):
    client, case, analysis, rep = built
    wb = _wb(built)
    book = evaluate(wb)
    ws = wb["Reconciliation"]
    checked = 0
    for r in range(8, ws.max_row + 1):
        if ws.cell(r, 1).value in (None, "Overall"):
            continue
        py, xl = ws.cell(r, 3).value, book.value("Reconciliation", f"D{r}")
        assert not isinstance(xl, XlErr), (ws.cell(r, 1).value, ws.cell(r, 2).value)
        measure = ws.cell(r, 2).value
        if isinstance(py, (int, float)):
            tol = 1e-6 if measure == "ROI" else 0.0101
            assert abs(float(xl) - py) <= tol, (ws.cell(r, 1).value, measure, py, xl)
        else:
            assert xl == py, (measure, py, xl)
        assert book.value("Reconciliation", f"F{r}") == "OK", (ws.cell(r, 1).value, measure)
        checked += 1
    assert checked >= 27  # 9 measures x worst / expected / best
    assert book.value("Reconciliation", f"B{ws.max_row}") == "ALL RECONCILED"
    assert book.value("Summary", "B13") == "ALL RECONCILED"


def test_workbook_cash_flow_matches_every_stored_month(built):
    client, case, analysis, rep = built
    wb = _wb(built)
    book = evaluate(wb)
    with client.app_.state.session_factory() as s:
        stored = s.execute(text("select cp.period_index, cp.net, cp.cumulative_net, cp.benefit from poc6.cashflow_periods cp join poc6.scenario_results sr on sr.id = cp.scenario_result_id "
                                "where sr.analysis_id = :a and sr.scenario_kind = 'expected' order by cp.period_index"), {"a": analysis["id"]}).all()
    assert len(stored) == 37
    for t, net, cum, ben in stored:
        r = 4 + t
        assert abs(book.value("CashFlow", f"F{r}") - float(net)) < 0.0101, t
        assert abs(book.value("CashFlow", f"G{r}") - float(cum)) < 0.0101, t
        assert abs(book.value("CashFlow", f"D{r}") - float(ben)) < 0.0101, t


def test_changing_an_input_cell_changes_the_result_proving_formulas_are_live(built):
    wb = _wb(built)
    base = evaluate(wb)
    before = base.value("Summary", "B8")  # net benefit
    ws = wb["Benefits"]
    ws["F5"].value = float(ws["F5"].value) * 2  # double the value per unit of the first benefit
    after = evaluate(wb).value("Summary", "B8")
    assert after > before


def test_workbook_reproduces_the_engine_from_the_stored_snapshot(built):
    client, case, analysis, rep = built
    with client.app_.state.session_factory() as s:
        snap = s.execute(text("select input_snapshot, input_hash from poc6.financial_analyses where id = :a"), {"a": analysis["id"]}).one()
    rebuilt = engine_input.from_snapshot(snap[0])
    assert input_hash(rebuilt) == snap[1]  # the exporter's input is exactly what the engine analysed
    assert len(analyse(rebuilt).scenarios) >= 3


def test_sources_sheet_lists_assumptions_and_evidence(built):
    wb = _wb(built)
    text_ = "\n".join(str(c.value) for row in wb["Sources"].iter_rows() for c in row if c.value)
    assert "Assumptions (accepted)" in text_ and "Evidence behind each accepted item" in text_
    assert "unconfirmed estimate" in text_ or "user entry" in text_  # items without a source are labelled as such
    assert "Reference library rows cited" in text_


def test_summary_carries_draft_notice_and_status(built):
    ws = _wb(built)["Summary"]
    assert "DRAFT" in ws["A2"].value and "Not approved for client delivery" in ws["A2"].value
    assert "engine 1.0.0" in ws["A3"].value


def test_markdown_and_json_report_now_include_traceability(built):
    client, case, analysis, rep = built
    md = _download(client, rep["id"], "md").text
    assert "Sources, evidence and estimation ranges" in md and "Estimation range" in md
    sec = next(s for s in json.loads(_download(client, rep["id"], "json").text)["sections"] if s["key"] == "traceability")
    assert sec["tables"][0]["rows"] and all(len(r) == 7 for r in sec["tables"][0]["rows"])


def test_every_shape_stays_inside_the_slide(built):
    prs = _deck(built)
    for n, slide in enumerate(prs.slides, start=1):
        for sh in slide.shapes:
            assert sh.left >= 0 and sh.top >= 0, (n, sh.name)
            assert sh.left + sh.width <= prs.slide_width + 10, (n, sh.name, "right edge")
            assert sh.top + sh.height <= prs.slide_height + 10, (n, sh.name, "bottom edge")


def test_save_export_samples_when_requested(built, tmp_path):
    """SAVE_EXPORT_SAMPLES=<dir> keeps the generated files (synthetic test data) as documentation examples."""
    import os

    client, case, analysis, rep = built
    target = os.environ.get("SAVE_EXPORT_SAMPLES")
    if not target:
        pytest.skip("set SAVE_EXPORT_SAMPLES=<directory> to keep the generated sample files")
    os.makedirs(target, exist_ok=True)
    for fmt in ("pptx", "xlsx", "md"):
        with open(os.path.join(target, f"sample-business-case-report.{fmt}"), "wb") as fh:
            fh.write(_download(client, rep["id"], fmt).content)
