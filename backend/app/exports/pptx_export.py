"""Client-ready PowerPoint deck built from the stored report content and the stored analysis results.

Every figure on a slide is either a display string copied from the report content (each of those carries a ref to its database row) or a stored
value from scenario_results / cashflow_periods used for a chart. Nothing is calculated or estimated here. The deck is always marked as a draft:
no approval can be recorded in this version (see docs/approval-and-authorisation.md).
"""
from __future__ import annotations

import io
from decimal import Decimal
from typing import Any

from pptx import Presentation
from pptx.chart.data import CategoryChartData
from pptx.dml.color import RGBColor
from pptx.enum.chart import XL_CHART_TYPE, XL_LEGEND_POSITION
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Emu, Inches, Pt

from app.exports.context import ExportContext

NAVY, TEAL, GREY, LIGHT, RED, AMBER = (RGBColor(0x1F, 0x38, 0x64), RGBColor(0x0E, 0x7C, 0x86), RGBColor(0x59, 0x59, 0x59), RGBColor(0xF2, 0xF5, 0xF9),
                                       RGBColor(0xC0, 0x00, 0x00), RGBColor(0xFF, 0xF2, 0xCC))
WHITE = RGBColor(255, 255, 255)
FONT = "Calibri"
W, H = Inches(13.333), Inches(7.5)
ROWS_PER_SLIDE = 7


def _clip(text: Any, n: int = 110) -> str:
    s = " ".join(str(text if text is not None else "").split())
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


def _cell_text(cell: Any) -> str:
    return str(cell["display"]) if isinstance(cell, dict) else str(cell)


class Deck:
    def __init__(self, ctx: ExportContext) -> None:
        self.ctx = ctx
        self.prs = Presentation()
        self.prs.slide_width, self.prs.slide_height = W, H
        self.blank = self.prs.slide_layouts[6]
        self.sections = {s["key"]: s for s in ctx.content["sections"]}

    # ------------------------------------------------------------------ primitives
    def text(self, slide, left, top, width, height, text: str, size: int = 14, bold: bool = False, color: RGBColor = GREY, align=PP_ALIGN.LEFT, anchor=MSO_ANCHOR.TOP):
        box = slide.shapes.add_textbox(left, top, width, height)
        tf = box.text_frame
        tf.word_wrap, tf.vertical_anchor = True, anchor
        p = tf.paragraphs[0]
        p.alignment = align
        r = p.add_run()
        r.text = text
        r.font.size, r.font.bold, r.font.color.rgb, r.font.name = Pt(size), bold, color, FONT
        return box

    def bullets(self, slide, items: list[str], left, top, width, height, size: int = 15, limit: int = 8, clip: int = 230) -> None:
        box = slide.shapes.add_textbox(left, top, width, height)
        tf = box.text_frame
        tf.word_wrap = True
        shown = items[:limit]
        for i, item in enumerate(shown):
            p = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
            r = p.add_run()
            r.text = "•  " + _clip(item, clip)
            r.font.size, r.font.color.rgb, r.font.name = Pt(size), GREY, FONT
            p.space_after = Pt(8)
        if len(items) > limit:
            p = tf.add_paragraph()
            r = p.add_run()
            r.text = f"+ {len(items) - limit} more - see the Excel workbook or the full report"
            r.font.size, r.font.italic, r.font.color.rgb, r.font.name = Pt(11), True, GREY, FONT

    def slide(self, title: str, subtitle: str | None = None):
        s = self.prs.slides.add_slide(self.blank)
        self.text(s, Inches(0.5), Inches(0.3), Inches(10.6), Inches(0.8), title, 28, True, NAVY, anchor=MSO_ANCHOR.MIDDLE)
        bar = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.5), Inches(1.1), Inches(12.33), Emu(22000))
        bar.fill.solid(), bar.line.fill.background()
        bar.fill.fore_color.rgb = TEAL
        # The DRAFT / APPROVED status is shown on the title slide only, not on every slide.
        if subtitle:
            self.text(s, Inches(0.5), Inches(1.18), Inches(12.3), Inches(0.5), subtitle, 12, False, GREY)
        n = len(self.prs.slides)
        self.text(s, Inches(0.5), Inches(7.05), Inches(11.5), Inches(0.3), "Figures are stored results of the deterministic financial engine", 9, False, GREY)
        self.text(s, Inches(12.2), Inches(7.05), Inches(0.7), Inches(0.3), str(n), 9, False, GREY, PP_ALIGN.RIGHT)
        return s

    def kpi(self, slide, left, top, label: str, value: str, width=Inches(2.9), height=Inches(1.25)) -> None:
        card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, left, top, width, height)
        card.fill.solid()
        card.fill.fore_color.rgb = LIGHT
        card.line.color.rgb = TEAL
        self.text(slide, left + Inches(0.1), top + Inches(0.08), width - Inches(0.2), Inches(0.35), label, 12, False, GREY)
        self.text(slide, left + Inches(0.1), top + Inches(0.45), width - Inches(0.2), Inches(0.7), _clip(value, 40), 20 if len(value) < 24 else 14, True, NAVY, anchor=MSO_ANCHOR.MIDDLE)

    def table(self, slide, columns: list[str], rows: list[list[Any]], left, top, width, widths: list[float] | None = None, size: int = 11, clip: int = 60) -> None:
        shape = slide.shapes.add_table(len(rows) + 1, len(columns), left, top, width, Inches(0.38) * (len(rows) + 1))
        tbl = shape.table
        total = sum(widths) if widths else len(columns)
        for i in range(len(columns)):
            tbl.columns[i].width = int(width * ((widths[i] if widths else 1) / total))
        for j, label in enumerate(columns):
            c = tbl.cell(0, j)
            c.text = label
            c.fill.solid()
            c.fill.fore_color.rgb = NAVY
            for p in c.text_frame.paragraphs:
                for r in p.runs:
                    r.font.size, r.font.bold, r.font.color.rgb, r.font.name = Pt(size), True, WHITE, FONT
        for i, row in enumerate(rows, start=1):
            for j, value in enumerate(row):
                c = tbl.cell(i, j)
                c.text = _clip(_cell_text(value), clip)
                c.fill.solid()
                c.fill.fore_color.rgb = LIGHT if i % 2 == 0 else WHITE
                for p in c.text_frame.paragraphs:
                    for r in p.runs:
                        r.font.size, r.font.color.rgb, r.font.name = Pt(size), GREY, FONT

    def chart(self, slide, kind, categories: list[str], series: dict[str, list[Decimal]], left, top, width, height, legend: bool = True, fmt: str = "#,##0") -> None:
        data = CategoryChartData()
        data.categories = categories
        for name, values in series.items():
            data.add_series(name, [float(v) for v in values])  # chart axis only; labels elsewhere are the stored display strings
        gf = slide.shapes.add_chart(kind, left, top, width, height, data)
        ch = gf.chart
        ch.has_legend = legend and len(series) > 1
        if ch.has_legend:
            ch.legend.position, ch.legend.include_in_layout = XL_LEGEND_POSITION.BOTTOM, False
        ch.font.size, ch.font.name = Pt(11), FONT
        try:
            ch.value_axis.tick_labels.number_format, ch.value_axis.tick_labels.number_format_is_linked = fmt, False
            ch.value_axis.has_major_gridlines = True
        except AttributeError:
            pass

    # ------------------------------------------------------------------ content helpers
    def section_lines(self, key: str) -> list[str]:
        s = self.sections.get(key)
        return [*s["paragraphs"], *s["bullets"]] if s else []

    def paged_table(self, title: str, columns: list[str], rows: list[list[Any]], widths: list[float], subtitle: str | None = None, per: int = ROWS_PER_SLIDE,
                    size: int = 11, clip: int = 60, empty: str = "No items.") -> None:
        pages = [rows[i:i + per] for i in range(0, len(rows), per)] or [[]]
        for n, page in enumerate(pages, start=1):
            s = self.slide(title if len(pages) == 1 else f"{title} ({n}/{len(pages)})", subtitle)
            if not page:
                self.text(s, Inches(0.7), Inches(2.0), Inches(11), Inches(0.6), empty, 16, False, GREY)
            else:
                self.table(s, columns, page, Inches(0.5), Inches(1.8), Inches(12.33), widths, size, clip)

    def table_of(self, key: str, index: int = 0) -> dict | None:
        s = self.sections.get(key)
        return s["tables"][index] if s and len(s["tables"]) > index else None

    # ------------------------------------------------------------------ slides
    def build(self) -> bytes:
        ctx, case = self.ctx, self.ctx.case
        # 1 title
        s = self.prs.slides.add_slide(self.blank)
        band = s.shapes.add_shape(MSO_SHAPE.RECTANGLE, 0, 0, W, Inches(7.5))
        band.fill.solid(), band.line.fill.background()
        band.fill.fore_color.rgb = NAVY
        tag = self.text(s, Inches(0.8), Inches(1.4), Inches(2.2), Inches(0.5), ctx.tag, 16, True, RGBColor(0xFF, 0xC0, 0x00), PP_ALIGN.CENTER, MSO_ANCHOR.MIDDLE)
        tag.line.color.rgb = RGBColor(0xFF, 0xC0, 0x00)
        self.text(s, Inches(0.8), Inches(2.2), Inches(11.5), Inches(1.4), case.title, 38, True, WHITE, anchor=MSO_ANCHOR.MIDDLE)
        self.text(s, Inches(0.8), Inches(3.7), Inches(11.5), Inches(0.5), "AI business case" + (f" for {case.company_name}" if case.company_name else ""), 20, False, WHITE)
        self.text(s, Inches(0.8), Inches(4.3), Inches(11.5), Inches(0.5), f"{ctx.currency} | {case.horizon_months}-month horizon | {ctx.status_line}", 14, False, WHITE)
        self.text(s, Inches(0.8), Inches(6.3), Inches(11.5), Inches(0.6), ctx.notice, 14, True, RGBColor(0xFF, 0xC0, 0x00))

        # 2 executive summary
        t = self.table_of("executive_summary")
        s = self.slide("Executive summary", "Expected case over the full horizon")
        cells = {r[0]: _cell_text(r[1]) for r in t["rows"]} if t else {}
        keys = ["Return on investment (ROI)", "Net present value (NPV)", "Payback period", "Net benefit over the horizon", "Total costs", "Total benefits"]
        for i, k in enumerate(keys):
            self.kpi(s, Inches(0.5 + (i % 3) * 4.15), Inches(1.8 + (i // 3) * 1.45), k, cells.get(k, "n/a"), width=Inches(3.95))
        self.bullets(s, self.section_lines("executive_summary"), Inches(0.5), Inches(4.8), Inches(12.3), Inches(2.1), 14, 4, 260)

        # 3 business problem / 4 AI solution
        s = self.slide("Business problem")
        self.bullets(s, self.section_lines("problem_statement"), Inches(0.7), Inches(1.6), Inches(11.9), Inches(5.2), 18, 6, 400)
        s = self.slide("Proposed AI solution")
        self.bullets(s, self.section_lines("proposed_solution"), Inches(0.7), Inches(1.6), Inches(11.9), Inches(5.2), 18, 7, 360)

        # 5 implementation approach (from the start months of accepted cost items)
        one_time = sorted((c for c in ctx.costs if c.cost_type == "one_time"), key=lambda c: (c.start_month, c.name))
        recurring = sorted((c for c in ctx.costs if c.cost_type == "recurring"), key=lambda c: (c.start_month, c.name))
        rows = [[f"Month {c.start_month}", c.name, c.category.replace("_", " "), "One-time"] for c in one_time] + \
               [[f"From month {max(c.start_month, 1)}", c.name, c.category.replace("_", " "), f"Recurring ({c.frequency})"] for c in recurring]
        self.paged_table("Implementation approach", ["When", "Activity / cost item", "Category", "Type"], rows, [1.6, 5.2, 2.5, 2.4],
                         "Phasing follows the start months of the accepted cost items; no further schedule has been assumed.", empty="No cost items have been accepted.")

        # 6 cost breakdown
        ct = self.table_of("implementation_costs")
        crow = [[r[0], r[1], r[2], r[3], r[4], r[5]] for r in ct["rows"]] if ct else []
        self.paged_table("Cost breakdown", ["Item", "Category", "Type", "Frequency", "Amount", "Unit cost"], crow, [4, 2, 1.5, 1.5, 1.8, 1.8],
                         "Accepted cost items (amounts as entered; variable costs are volume x unit cost)", empty="No cost items have been accepted.")
        ex = ctx.expected
        s = self.slide("Cost summary", "Expected case")
        self.chart(s, XL_CHART_TYPE.COLUMN_CLUSTERED, ["Initial investment", "Recurring costs", "Total costs"],
                   {"Costs": [ex.initial_investment, ex.total_recurring_costs, ex.total_costs]}, Inches(0.5), Inches(1.8), Inches(7.2), Inches(4.9), legend=False)
        totals = self.table_of("implementation_costs", 1)
        if totals:
            self.table(s, totals["columns"], totals["rows"], Inches(8.0), Inches(2.2), Inches(4.8), [2.2, 2.2], 12, 40)

        # 7 benefits
        bt = self.table_of("benefits")
        brow = [[r[0], r[1], r[2], r[6], r[7]] for r in bt["rows"]] if bt else []
        self.paged_table("Expected benefits", ["Item", "Type", "Method", "Realisation rate", "Treatment"], brow, [4, 2, 2, 1.8, 1.8],
                         "Benefits are ranges built from time savings, error reduction and revenue upside; only items marked 'included in ROI' count towards ROI.",
                         empty="No benefit items have been accepted.")
        totals = self.table_of("benefits", 1)
        if totals:
            s = self.slide("Benefit totals", "Expected case")
            self.table(s, totals["columns"], totals["rows"], Inches(0.5), Inches(1.9), Inches(7.5), [3.5, 3.5], 14, 60)

        # 8 ROI / NPV / payback
        fs = self.table_of("financial_summary", 0)
        s = self.slide("ROI, NPV and payback", "Expected case, from the deterministic financial engine")
        for i, k in enumerate(("Return on investment (ROI)", "Net present value (NPV)", "Payback period", "Net benefit over the horizon")):
            self.kpi(s, Inches(0.5 + i * 3.1), Inches(1.8), k, cells.get(k, "n/a"), width=Inches(2.95))
        annual = self.table_of("financial_summary", 1)
        if annual:
            self.table(s, annual["columns"], annual["rows"][:6], Inches(0.5), Inches(3.4), Inches(12.33), [1.2, 2, 2, 2, 2], 12, 40)
        flow = ctx.cashflow.get(ex.id, [])
        if flow:
            s = self.slide("Cumulative net cash flow", f"Expected case, month 0 to {flow[-1].period_index} (stored monthly results)")
            self.chart(s, XL_CHART_TYPE.LINE, [str(p.period_index) for p in flow], {"Cumulative net cash flow": [p.cumulative_net for p in flow]},
                       Inches(0.5), Inches(1.8), Inches(12.33), Inches(5.0), legend=False)

        # 9 scenarios
        rows = [[r[0], r[2], r[3], r[4], r[5], r[6], r[7]] for r in fs["rows"]] if fs else []
        s = self.slide("Best, expected and worst scenarios", "Scenarios are adjustments applied to the expected case; all results are engine output")
        self.table(s, ["Scenario", "Total costs", "Total benefits", "Net benefit", "ROI", "NPV", "Payback"], rows[:6], Inches(0.5), Inches(1.8), Inches(12.33),
                   [2.2, 2, 2, 2, 1.2, 2, 2.4], 11, 45)
        three = [r for r in ctx.results if r.scenario_kind in ("worst", "expected", "best")]
        if three:
            self.chart(s, XL_CHART_TYPE.COLUMN_CLUSTERED, [r.scenario_name for r in three], {"Net benefit": [r.net_benefit for r in three]}, Inches(0.5), Inches(4.2),
                       Inches(6.2), Inches(2.7), legend=False)
        self.bullets(s, self.section_lines("scenarios"), Inches(7.0), Inches(4.2), Inches(5.8), Inches(2.7), 11, 4, 200)
        if ctx.sensitivity:
            self.paged_table("Sensitivity: what moves the result most", ["Rank", "Driver", "Parameter", "Net benefit (low)", "Net benefit (high)"],
                             [[str(x.rank), x.driver_label, x.parameter.replace("_", " "), f"{ctx.currency} {x.net_benefit_low:,.2f}", f"{ctx.currency} {x.net_benefit_high:,.2f}"]
                              for x in ctx.sensitivity[:6]], [0.8, 5, 2, 2.2, 2.2], "One driver varied at a time (stored engine output)", per=6)

        # 10 risks
        rt = self.table_of("risks")
        self.paged_table("Risks", ["Risk", "Category", "Likelihood", "Impact", "Mitigation"], [[r[0], r[1], r[2], r[3], r[4]] for r in rt["rows"]] if rt else [],
                         [4, 1.6, 1.4, 1.4, 4.2], "Accepted risks only", per=6, clip=80, empty="No risks have been accepted for this case.")

        # 11 assumptions and sources
        s = self.slide("Key assumptions")
        self.bullets(s, self.section_lines("assumptions"), Inches(0.7), Inches(1.6), Inches(11.9), Inches(5.2), 15, 8, 260)
        tr = self.table_of("traceability")
        self.paged_table("Sources, evidence and estimation ranges", ["Item", "Evidence", "Confidence", "Estimation range", "Sources"],
                         [[r[0], r[2], r[3], r[4], r[5]] for r in tr["rows"]] if tr else [], [3, 1.6, 1.2, 3.2, 4.4],
                         "Ranges are multipliers of the expected value. 'unconfirmed estimate' = no source; confirm before relying on it.", per=6, size=10, clip=90,
                         empty="No accepted cost or benefit items.")
        if ctx.references:
            self.paged_table("Pricing and benchmark references used", ["Reference", "Source", "Date", "Range (low - high)", "Verification"],
                             [[r.name, r.source_name, r.source_date.isoformat() if r.source_date else "n/a",
                               f"{r.value_low:f} - {r.value_high:f} {r.unit}".replace(".000000", ""), r.verification_status] for r in ctx.references.values()],
                             [3, 3.6, 1.4, 3, 1.6], "Library rows cited by accepted items", per=6, size=10, clip=80)

        # 12 recommendation + approval
        s = self.slide("Recommendations")
        rec = self.sections.get("recommendation")
        self.bullets(s, [*(rec["paragraphs"] if rec else []), *(rec["bullets"] if rec else [])], Inches(0.7), Inches(1.6), Inches(11.9), Inches(3.0), 16, 5, 360)
        lim = self.sections.get("limitations")
        if lim and lim["bullets"]:
            self.text(s, Inches(0.7), Inches(4.7), Inches(11.9), Inches(0.4), "Limitations", 14, True, NAVY)
            self.bullets(s, lim["bullets"], Inches(0.7), Inches(5.1), Inches(11.9), Inches(1.8), 12, 4, 220)

        s = self.slide("Approval requirements", f"Case status at generation: {case.status.replace('_', ' ')}")
        steps = [
            ("Consultant review of agent proposals", "Items shown here were accepted by a person; the accepting name is recorded but is not an authenticated identity."),
            ("Client finance validation of baseline figures", "NOT RECORDED - the application has no individual authentication, so this cannot be captured."),
            ("Consultant review of scenarios and risks", "Accepted scenarios and risks are included; the reviewer name is not authenticated."),
            ("Final sign-off before client delivery", "NOT RECORDED - this deck must not be sent to the client until sign-off is obtained outside the tool."),
        ]
        for i, (head, body) in enumerate(steps):
            top = Inches(1.8 + i * 1.2)
            box = s.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(0.7), top, Inches(11.9), Inches(1.05))
            box.fill.solid()
            box.fill.fore_color.rgb = AMBER if body.startswith("NOT RECORDED") else LIGHT
            box.line.color.rgb = TEAL
            self.text(s, Inches(0.9), top + Inches(0.05), Inches(11.5), Inches(0.4), f"{i + 1}. {head}", 15, True, NAVY)
            self.text(s, Inches(0.9), top + Inches(0.48), Inches(11.5), Inches(0.5), body, 12, False, GREY)

        out = io.BytesIO()
        self.prs.save(out)
        return out.getvalue()


def build_deck(ctx: ExportContext) -> bytes:
    return Deck(ctx).build()
