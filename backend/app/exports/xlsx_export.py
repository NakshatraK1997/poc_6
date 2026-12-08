"""Excel workbook with live formulas that recompute the engine's cash flow, ROI, NPV and payback from visible input cells.

Layout
  Summary        headline figures (formulas), narrative, reconciliation status
  Inputs         horizon, discount rate, volume drivers  (blue on yellow = input cell)
  Costs/Benefits base item parameters (inputs), evidence, confidence, estimation range, sources
  M_<scenario>   one model sheet per scenario: scenario factors (inputs) x base inputs -> monthly series, totals, ROI, NPV, payback
  CashFlow       monthly and annual cash flow of the expected case (links)
  Scenarios      comparison (links to the model sheets)
  Sensitivity    stored output of the Python engine (not recalculated in Excel)
  Reconciliation Python engine results (stored, static) beside the workbook formulas, difference and status
  Sources        assumptions and source references

Scenario handling: the engine's own `apply_scenario` produces the adjusted inputs; each model sheet stores them as factors / values next to the
base inputs, so the workbook reproduces the stored result. Nothing is estimated here and the engine is not changed.
"""
from __future__ import annotations

import io
import re
from dataclasses import replace
from decimal import Decimal
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter as L

from app.exports.context import ExportContext, range_text, source_text
from app.finance.money import engine_context
from app.finance.scenarios import apply_scenario
from app.finance.types import ScenarioSpec
from app.finance.validation import validate_input

BLUE = Font(color="0000FF")
GREEN = Font(color="006100")
BOLD = Font(bold=True)
TITLE = Font(bold=True, size=13)
HEAD_FILL = PatternFill("solid", fgColor="1F3864")
HEAD_FONT = Font(bold=True, color="FFFFFF")
INPUT_FILL = PatternFill("solid", fgColor="FFF2CC")
KPI_FILL = PatternFill("solid", fgColor="E2EFDA")
WARN_FILL = PatternFill("solid", fgColor="FCE4D6")
MONEY = "#,##0.00;[Red]-#,##0.00"
FACTOR = "0.000000"
TOL_MONEY, TOL_RATIO = Decimal("0.01"), Decimal("0.000001")
N_REF, DISC_REF, MR_REF = "Inputs!$B$4", "Inputs!$B$5", "Inputs!$B$6"
FIXED_SHEETS = {"Summary", "Inputs", "Costs", "Benefits", "CashFlow", "Scenarios", "Sensitivity", "Reconciliation", "Sources"}


def _f(v: Any) -> Any:
    """Decimal -> float for a cell (Excel numbers are binary floating point; the engine itself stays on Decimal)."""
    return float(v) if isinstance(v, Decimal) else v


def _head(ws, row: int, labels: list[str], col: int = 1) -> None:
    for i, label in enumerate(labels):
        c = ws.cell(row, col + i, label)
        c.font, c.fill = HEAD_FONT, HEAD_FILL
        c.alignment = Alignment(wrap_text=True, vertical="center")


def _inp(cell, value, fmt: str | None = None) -> None:
    cell.value = _f(value)
    cell.font, cell.fill = BLUE, INPUT_FILL
    if fmt:
        cell.number_format = fmt


def _title(ws, text: str) -> None:
    ws["A1"] = text
    ws["A1"].font = TITLE


def _sheet_name(prefix: str, name: str, used: set[str]) -> str:
    base = (prefix + re.sub(r"[^A-Za-z0-9]+", "", name.title()))[:28]
    out, n = base, 2
    while out in used:
        out, n = f"{base[:26]}{n}", n + 1
    used.add(out)
    return out


def _factor(adjusted: Decimal | None, base: Decimal | None) -> Decimal:
    """Scenario factor = adjusted / base (1 when the base is empty or zero, where scaling has no effect)."""
    if base in (None, 0) or adjusted is None:
        return Decimal(1)
    return adjusted / base


def build_workbook(ctx: ExportContext) -> bytes:
    inp = ctx.engine_input
    n = inp.config.horizon_months
    wb = Workbook()
    ws_sum = wb.active
    ws_sum.title = "Summary"
    ws_in, ws_c, ws_b = wb.create_sheet("Inputs"), wb.create_sheet("Costs"), wb.create_sheet("Benefits")

    # ---------------------------------------------------------------- Inputs
    _title(ws_in, "Inputs and assumptions (blue on yellow = input cell)")
    for i, (label, value, fmt) in enumerate((("Currency", ctx.currency, None), ("Horizon (months)", n, "0"),
                                             ("Discount rate (annual; blank = no NPV)", inp.config.discount_rate_annual, "0.0%")), start=3):
        ws_in.cell(i, 1, label)
        _inp(ws_in.cell(i, 2), value, fmt)
    ws_in["A6"], ws_in["B6"] = "Monthly discount rate (formula)", '=IF(B5="","",(1+B5)^(1/12)-1)'
    ws_in["B6"].number_format = "0.000000%"
    ws_in["A8"], ws_in["A8"].font = "Volume drivers (case inputs)", BOLD
    _head(ws_in, 9, ["Key", "Value", "Unit"])
    for i, (key, v) in enumerate(sorted(inp.inputs.items()), start=10):
        ws_in.cell(i, 1, key)
        _inp(ws_in.cell(i, 2), v.value)
        ws_in.cell(i, 3, v.unit)
    ws_in.column_dimensions["A"].width, ws_in.column_dimensions["B"].width = 42, 18

    # ---------------------------------------------------------------- Costs / Benefits (base inputs)
    with engine_context():
        _, cost_vol, ben_vol = validate_input(inp)
    costs = tuple(replace(c, volume_per_month=cost_vol[c.id], volume_input_key=None) if c.cost_method == "volume_x_unit" and c.cost_type == "recurring" else c
                  for c in inp.cost_items)
    benefits = tuple(replace(b, volume_per_month=ben_vol[b.id], volume_input_key=None) if b.calc_method != "fixed_monthly" else b for b in inp.benefit_items)
    cost_rows = {str(c.id): c for c in ctx.costs}
    ben_rows = {str(b.id): b for b in ctx.benefits}

    _title(ws_c, "Cost items - base (expected) inputs")
    ws_c["A2"] = "One-time variable costs use quantity x unit cost; recurring variable costs use monthly volume x unit cost; fixed costs use the amount."
    _head(ws_c, 4, ["Item", "Category", "Type", "Method", "Amount (fixed)", "Unit cost", "Volume per month / quantity", "Frequency", "Frequency divisor", "Start month",
                    "End month (blank = horizon)", "Annual escalation", "Volume ramp (months)", "Confidence", "Evidence", "Range low (x)", "Range high (x)", "Sources",
                    "Rationale / assumptions"])
    C0 = 5
    for i, c in enumerate(costs):
        r, row = C0 + i, cost_rows.get(str(c.id))
        ws_c.cell(r, 1, c.name), ws_c.cell(r, 2, c.category)
        _inp(ws_c.cell(r, 3), c.cost_type), _inp(ws_c.cell(r, 4), c.cost_method)
        _inp(ws_c.cell(r, 5), c.amount, MONEY), _inp(ws_c.cell(r, 6), c.unit_cost, "#,##0.0000")
        _inp(ws_c.cell(r, 7), c.quantity if c.cost_type == "one_time" else c.volume_per_month, "#,##0.00")
        _inp(ws_c.cell(r, 8), c.frequency)
        ws_c.cell(r, 9, f'=IF(H{r}="quarterly",3,IF(H{r}="annual",12,1))')
        _inp(ws_c.cell(r, 10), c.start_month, "0"), _inp(ws_c.cell(r, 11), c.end_month, "0")
        _inp(ws_c.cell(r, 12), c.annual_escalation_rate, "0.0%"), _inp(ws_c.cell(r, 13), c.volume_ramp_months, "0")
        ws_c.cell(r, 14, getattr(row, "confidence", None)), ws_c.cell(r, 15, (getattr(row, "evidence_type", None) or "").replace("_", " "))
        ws_c.cell(r, 16, _f(c.uncertainty_low_rate)), ws_c.cell(r, 17, _f(c.uncertainty_high_rate))
        ws_c.cell(r, 18, source_text(row, ctx.references) if row else ""), ws_c.cell(r, 19, getattr(row, "rationale", None))
    _title(ws_b, "Benefit items - base (expected) inputs")
    ws_b["A2"] = ("time_x_rate: volume x minutes saved x value per hour / 60 x capture rate; unit_saving: volume x quantity x value x capture rate; "
                  "fixed_monthly: amount x capture rate.")
    _head(ws_b, 4, ["Item", "Benefit type", "Method", "Volume per month", "Quantity saved per unit", "Value per unit", "Fixed monthly amount", "Capture (realisation) rate",
                    "Ramp-up (months)", "Start month", "End month (blank = horizon)", "Counts in ROI (yes/no)", "Confidence", "Evidence", "Range low (x)", "Range high (x)",
                    "Sources", "Rationale / assumptions"])
    B0 = 5
    for i, b in enumerate(benefits):
        r, row = B0 + i, ben_rows.get(str(b.id))
        ws_b.cell(r, 1, b.name), ws_b.cell(r, 2, b.benefit_type)
        _inp(ws_b.cell(r, 3), b.calc_method), _inp(ws_b.cell(r, 4), b.volume_per_month, "#,##0.00")
        _inp(ws_b.cell(r, 5), b.quantity_saved_per_unit, "#,##0.00"), _inp(ws_b.cell(r, 6), b.value_per_unit, MONEY)
        _inp(ws_b.cell(r, 7), b.fixed_monthly_amount, MONEY), _inp(ws_b.cell(r, 8), b.realisation_rate, "0.0%")
        _inp(ws_b.cell(r, 9), b.ramp_months, "0"), _inp(ws_b.cell(r, 10), b.start_month, "0"), _inp(ws_b.cell(r, 11), b.end_month, "0")
        _inp(ws_b.cell(r, 12), "yes" if b.include_in_roi else "no")
        ws_b.cell(r, 13, getattr(row, "confidence", None)), ws_b.cell(r, 14, (getattr(row, "evidence_type", None) or "").replace("_", " "))
        ws_b.cell(r, 15, _f(b.uncertainty_low_rate)), ws_b.cell(r, 16, _f(b.uncertainty_high_rate))
        ws_b.cell(r, 17, source_text(row, ctx.references) if row else ""), ws_b.cell(r, 18, getattr(row, "rationale", None))
    for ws in (ws_c, ws_b):
        ws.column_dimensions["A"].width = 38
        for i in range(2, 20):
            ws.column_dimensions[L(i)].width = 16

    # ---------------------------------------------------------------- one model sheet per scenario
    specs = list(inp.scenarios)
    if not any(s.kind == "expected" for s in specs):
        specs.append(ScenarioSpec("expected", "Expected"))
    specs.sort(key=lambda s: ({"worst": 0, "expected": 1, "best": 2, "custom": 3}[s.kind], s.name))
    used = set(FIXED_SHEETS)
    stored = {(r.scenario_kind, r.scenario_name): r for r in ctx.results}
    models: list[dict[str, Any]] = []
    for spec in specs:
        sc_costs, sc_bens, _ = apply_scenario(spec, costs, benefits)
        name = _sheet_name("M_", spec.kind if spec.kind != "custom" else spec.name, used)
        model = _model_sheet(wb.create_sheet(name), name, spec, costs, benefits, sc_costs, sc_bens, n, C0, B0)
        model["stored"] = stored.get((spec.kind, spec.name))
        models.append(model)

    _cashflow_sheet(wb.create_sheet("CashFlow"), next(m for m in models if m["spec"].kind == "expected"), n)
    _scenarios_sheet(wb.create_sheet("Scenarios"), models)
    _sensitivity_sheet(wb.create_sheet("Sensitivity"), ctx)
    overall = _reconciliation_sheet(wb.create_sheet("Reconciliation"), models)
    _sources_sheet(wb.create_sheet("Sources"), ctx)
    _summary_sheet(ws_sum, models, ctx, overall)
    for ws in wb.worksheets:
        ws.sheet_view.showGridLines = False
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


# ====================================================================== model sheet
def _model_sheet(ws, name: str, spec, base_costs, base_bens, sc_costs, sc_bens, n: int, C0: int, B0: int) -> dict[str, Any]:
    MC = 11  # first month column (t = 0)
    col = lambda t: L(MC + t)  # noqa: E731
    _title(ws, f"Scenario model: {spec.name} ({spec.kind})")
    ws["A2"] = ("Formulas recompute the engine's monthly series from the base inputs (Costs / Benefits sheets) times the scenario factors in blue, "
                "which come from the stored scenario adjustments.")
    nc, nb = len(base_costs), len(base_bens)
    HDR = 16
    cost0 = HDR + 1
    cost_end = cost0 + max(nc, 1) - 1
    ben_hdr = cost_end + 2
    ben0 = ben_hdr + 1
    ben_end = ben0 + max(nb, 1) - 1
    T = ben_end + 2
    r_ot, r_rec, r_ben, r_cap, r_net, r_cum, r_disc, r_pay = (T + i for i in range(8))
    tref = lambda t: f"{col(t)}${HDR}"  # noqa: E731

    _head(ws, HDR, ["Cost item", "Amount factor", "Unit-cost factor", "Volume factor", "Base value per period", "First month", "Last month", "", "", "Month t"])
    for t in range(n + 1):
        c = ws.cell(HDR, MC + t, t)
        c.font, c.fill = HEAD_FONT, HEAD_FILL
    for i, (bc, sc) in enumerate(zip(base_costs, sc_costs)):
        r, cr = cost0 + i, C0 + i
        ws.cell(r, 1, f"=Costs!A{cr}").font = GREEN
        _inp(ws.cell(r, 2), _factor(sc.amount, bc.amount), FACTOR)
        _inp(ws.cell(r, 3), _factor(sc.unit_cost, bc.unit_cost), FACTOR)
        one_time = bc.cost_type == "one_time"
        _inp(ws.cell(r, 4), _factor(sc.quantity if one_time else sc.volume_per_month, bc.quantity if one_time else bc.volume_per_month), FACTOR)
        ws.cell(r, 5, f'=IF(Costs!C{cr}="one_time",IF(Costs!D{cr}="fixed",Costs!E{cr}*B{r},Costs!G{cr}*D{r}*Costs!F{cr}*C{r}),'
                      f'IF(Costs!D{cr}="fixed",Costs!E{cr}*B{r}/Costs!I{cr},Costs!G{cr}*D{r}*Costs!F{cr}*C{r}))').number_format = "#,##0.0000"
        ws.cell(r, 6, f"=MAX(Costs!J{cr},1)")
        ws.cell(r, 7, f'=MIN(IF(Costs!K{cr}="",{N_REF},Costs!K{cr}),{N_REF})')
        for t in range(n + 1):
            x = tref(t)
            ws.cell(r, MC + t, f'=IF(Costs!$C{cr}="one_time",IF({x}=Costs!$J{cr},$E{r},0),IF(AND({x}>=$F{r},{x}<=$G{r}),'
                               f'$E{r}*(1+Costs!$L{cr})^INT(({x}-$F{r})/12)*IF(AND(Costs!$D{cr}="volume_x_unit",Costs!$M{cr}>0,{x}-$F{r}+1<Costs!$M{cr}),'
                               f'({x}-$F{r}+1)/Costs!$M{cr},1),0))').number_format = MONEY
    _head(ws, ben_hdr, ["Benefit item", "Volume factor", "Capture rate (scenario)", "Benefit factor", "Full-rate monthly value", "Start month (scenario)",
                        "Ramp months (scenario)", "Last month"])
    for i, (bb, sb) in enumerate(zip(base_bens, sc_bens)):
        r, br = ben0 + i, B0 + i
        ws.cell(r, 1, f"=Benefits!A{br}").font = GREEN
        _inp(ws.cell(r, 2), _factor(sb.volume_per_month, bb.volume_per_month), FACTOR)
        _inp(ws.cell(r, 3), sb.realisation_rate, "0.0000%")
        _inp(ws.cell(r, 4), sb.benefit_factor, FACTOR)
        ws.cell(r, 5, f'=IF(Benefits!C{br}="fixed_monthly",Benefits!G{br}*C{r}*D{r},Benefits!D{br}*B{r}*Benefits!E{br}*Benefits!F{br}*C{r}*D{r}'
                      f'/IF(Benefits!C{br}="time_x_rate",60,1))').number_format = "#,##0.0000"
        _inp(ws.cell(r, 6), sb.start_month, "0")
        _inp(ws.cell(r, 7), sb.ramp_months, "0")
        ws.cell(r, 8, f'=MIN(IF(Benefits!K{br}="",{N_REF},Benefits!K{br}),{N_REF})')
        for t in range(n + 1):
            x = tref(t)
            ws.cell(r, MC + t, f"=IF(AND({x}>=MAX($F{r},1),{x}<=$H{r}),IF(OR($G{r}=0,{x}-$F{r}+1>=$G{r}),$E{r},$E{r}*({x}-$F{r}+1)/$G{r}),0)").number_format = MONEY

    labels = {r_ot: "One-time costs", r_rec: "Recurring costs", r_ben: "Benefits counted in ROI", r_cap: "Capacity benefits (not in ROI)", r_net: "Net cash flow",
              r_cum: "Cumulative net cash flow", r_disc: "Discounted net cash flow", r_pay: "Payback helper (month the cumulative turns >= 0)"}
    for r, label in labels.items():
        ws.cell(r, 1, label).font = BOLD
    cost_rng = lambda t: f"{col(t)}{cost0}:{col(t)}{cost_end}"  # noqa: E731
    ben_rng = lambda t: f"{col(t)}{ben0}:{col(t)}{ben_end}"  # noqa: E731
    type_rng = f"Costs!$C${C0}:$C${C0 + max(nc, 1) - 1}"
    roi_rng = f"Benefits!$L${B0}:$L${B0 + max(nb, 1) - 1}"
    for t in range(n + 1):
        c = col(t)
        ws.cell(r_ot, MC + t, f'=SUMIF({type_rng},"one_time",{cost_rng(t)})' if nc else 0)
        ws.cell(r_rec, MC + t, f'=SUMIF({type_rng},"recurring",{cost_rng(t)})' if nc else 0)
        ws.cell(r_ben, MC + t, f'=SUMIF({roi_rng},"yes",{ben_rng(t)})' if nb else 0)
        ws.cell(r_cap, MC + t, f'=SUMIF({roi_rng},"no",{ben_rng(t)})' if nb else 0)
        ws.cell(r_net, MC + t, f"={c}{r_ben}-{c}{r_ot}-{c}{r_rec}")
        ws.cell(r_cum, MC + t, f"={c}{r_net}" if t == 0 else f"={col(t - 1)}{r_cum}+{c}{r_net}")
        ws.cell(r_disc, MC + t, f'=IF({DISC_REF}="",0,{c}{r_net}/(1+{MR_REF})^{tref(t)})')
        ws.cell(r_pay, MC + t, '=""' if t == 0 else f'=IF(AND({c}{r_cum}>=0,{col(t - 1)}{r_cum}<0),({tref(t)}-1)+(-{col(t - 1)}{r_cum})/{c}{r_net},"")')
        for r in (r_ot, r_rec, r_ben, r_cap, r_net, r_cum, r_disc):
            ws.cell(r, MC + t).number_format = MONEY
    first, last, second = col(0), col(n), col(1)
    m = {"initial": 4, "recurring": 5, "total_costs": 6, "total_benefits": 7, "capacity": 8, "net_benefit": 9, "roi": 10, "payback": 11, "npv": 12}
    ws.cell(3, 1, "Results (formulas)").font = BOLD
    defs = {
        "initial": ("Initial investment (all one-time costs)", f"=SUM({first}{r_ot}:{last}{r_ot})", MONEY),
        "recurring": ("Recurring costs over the horizon", f"=SUM({second}{r_rec}:{last}{r_rec})", MONEY),
        "total_costs": ("Total costs", f"=B{m['initial']}+B{m['recurring']}", MONEY),
        "total_benefits": ("Total benefits (counted in ROI)", f"=SUM({second}{r_ben}:{last}{r_ben})", MONEY),
        "capacity": ("Capacity benefits (not in ROI)", f"=SUM({second}{r_cap}:{last}{r_cap})", MONEY),
        "net_benefit": ("Net benefit", f"=B{m['total_benefits']}-B{m['total_costs']}", MONEY),
        "roi": ("ROI (net benefit / total costs)", f'=IF(B{m["total_costs"]}=0,"n/a",B{m["net_benefit"]}/B{m["total_costs"]})', "0.00%"),
        "payback": ("Payback (months)", f'=IF(B{m["total_benefits"]}=0,"n/a",IF({first}{r_cum}>=0,0,IF(COUNT({second}{r_pay}:{last}{r_pay})=0,"not reached",'
                                       f'MIN({second}{r_pay}:{last}{r_pay}))))', "0.00"),
        "npv": ("NPV (discounted net cash flow)", f'=IF({DISC_REF}="","n/a",SUM({first}{r_disc}:{last}{r_disc}))', MONEY),
    }
    for key, (label, formula, fmt) in defs.items():
        ws.cell(m[key], 1, label)
        c = ws.cell(m[key], 2, formula)
        c.number_format, c.fill = fmt, KPI_FILL
    ws.column_dimensions["A"].width = 44
    for i in range(2, 11):
        ws.column_dimensions[L(i)].width = 16
    ws.freeze_panes = ws.cell(HDR + 1, MC)
    return {"name": name, "spec": spec, "m": m, "rows": {"ot": r_ot, "rec": r_rec, "ben": r_ben, "cap": r_cap, "net": r_net, "cum": r_cum}, "MC": MC, "stored": None}


def _ref(m: dict, key: str) -> str:
    return f"{m['name']}!$B${m['m'][key]}"


# ====================================================================== cash flow / scenarios / sensitivity
def _cashflow_sheet(ws, m: dict, n: int) -> None:
    _title(ws, "Monthly cash flow - expected case (links to the model sheet)")
    _head(ws, 3, ["Month", "One-time costs", "Recurring costs", "Benefits (in ROI)", "Capacity benefits", "Net cash flow", "Cumulative"])
    rows = m["rows"]
    for t in range(n + 1):
        r, c = 4 + t, L(m["MC"] + t)
        ws.cell(r, 1, t)
        for j, key in enumerate(("ot", "rec", "ben", "cap", "net", "cum"), start=2):
            ws.cell(r, j, f"={m['name']}!{c}{rows[key]}").number_format = MONEY
    a0 = 4 + n + 3
    ws.cell(a0 - 1, 1, "Annual summary (year 1 includes month 0)").font = BOLD
    _head(ws, a0, ["Year", "Costs", "Benefits (in ROI)", "Net", "Cumulative at year end"])
    for y in range(1, (n + 11) // 12 + 1):
        lo, hi = (0 if y == 1 else 12 * (y - 1) + 1), min(12 * y, n)
        r = a0 + y
        ws.cell(r, 1, f"Year {y}")
        ws.cell(r, 2, f"=SUM(B{4 + lo}:C{4 + hi})").number_format = MONEY
        ws.cell(r, 3, f"=SUM(D{4 + lo}:D{4 + hi})").number_format = MONEY
        ws.cell(r, 4, f"=C{r}-B{r}").number_format = MONEY
        ws.cell(r, 5, f"=G{4 + hi}").number_format = MONEY
    for i in range(1, 8):
        ws.column_dimensions[L(i)].width = 20
    ws.freeze_panes = "B4"


def _adjustment_text(spec: ScenarioSpec) -> str:
    if not spec.adjustments:
        return "No adjustments (base assumptions)"
    return "; ".join(f"{a.parameter.replace('_', ' ')} {format(a.value.normalize(), 'f')}" + (f" on {a.target_type.replace('_', ' ')}" if a.target_type != "global" else "")
                     for a in spec.adjustments)


def _scenarios_sheet(ws, models) -> None:
    _title(ws, "Scenario comparison (formulas link to the model sheets)")
    _head(ws, 3, ["Scenario", "Kind", "Total costs", "Total benefits", "Net benefit", "ROI", "NPV", "Payback (months)", "Net benefit vs expected", "Adjustments applied"])
    exp_row = 4 + next(i for i, m in enumerate(models) if m["spec"].kind == "expected")
    for i, m in enumerate(models):
        r = 4 + i
        ws.cell(r, 1, m["spec"].name), ws.cell(r, 2, m["spec"].kind)
        for j, (key, fmt) in enumerate((("total_costs", MONEY), ("total_benefits", MONEY), ("net_benefit", MONEY), ("roi", "0.0%"), ("npv", MONEY), ("payback", "0.00")), start=3):
            ws.cell(r, j, f"={_ref(m, key)}").number_format = fmt
        ws.cell(r, 9, f"=E{r}-E{exp_row}").number_format = MONEY
        ws.cell(r, 10, _adjustment_text(m["spec"]))
    for i in range(1, 11):
        ws.column_dimensions[L(i)].width = 18
    ws.column_dimensions["J"].width = 70


def _sensitivity_sheet(ws, ctx: ExportContext) -> None:
    _title(ws, "Sensitivity analysis (one driver at a time, expected case)")
    ws["A2"] = "Stored output of the deterministic Python engine. These values are NOT recalculated in Excel; they are the figures behind the report."
    ws["A2"].fill = WARN_FILL
    _head(ws, 4, ["Rank", "Driver", "Parameter", "Low value", "Base value", "High value", "Net benefit (low)", "Net benefit (high)", "Swing (formula)", "ROI (low)", "ROI (high)",
                  "Payback low", "Payback high"])
    if not ctx.sensitivity:
        ws["A5"] = "No sensitivity results are stored for this analysis."
    for i, s in enumerate(ctx.sensitivity):
        r = 5 + i
        for j, v in enumerate([s.rank, s.driver_label, s.parameter, s.low_value, s.base_value, s.high_value, s.net_benefit_low, s.net_benefit_high, None, s.roi_low, s.roi_high,
                               s.payback_low, s.payback_high], start=1):
            ws.cell(r, j, _f(v))
        ws.cell(r, 9, f"=ABS(H{r}-G{r})")
        for j in (7, 8, 9):
            ws.cell(r, j).number_format = MONEY
    for i in range(1, 14):
        ws.column_dimensions[L(i)].width = 18
    ws.column_dimensions["B"].width = 46


# ====================================================================== reconciliation
def _reconciliation_sheet(ws, models) -> str:
    _title(ws, "Reconciliation: workbook formulas vs the deterministic Python engine")
    ws["A2"] = ("'Python engine' values are the results stored when the analysis ran (static; money and months to 2 decimals, ROI to 6). "
                "'Workbook' values are live formulas. Differences must be within the tolerances.")
    ws["A4"], ws["A5"] = "Tolerance - money and months", "Tolerance - ratios (ROI)"
    _inp(ws["B4"], TOL_MONEY, "0.000000")
    _inp(ws["B5"], TOL_RATIO, "0.000000")
    _head(ws, 7, ["Scenario", "Measure", "Python engine", "Workbook", "Difference", "Status"])
    r = first = 8
    for m in models:
        st = m["stored"]
        if st is None:
            continue
        payback_py = {"no_benefit": "n/a", "not_reached": "not reached"}.get(st.payback_status, st.payback_months)
        items = [("Initial investment", st.initial_investment, "initial", True), ("Recurring costs", st.total_recurring_costs, "recurring", True),
                 ("Total costs", st.total_costs, "total_costs", True), ("Total benefits", st.total_benefits, "total_benefits", True),
                 ("Capacity benefits", st.capacity_benefits, "capacity", True), ("Net benefit", st.net_benefit, "net_benefit", True),
                 ("ROI", "n/a" if st.roi is None else st.roi, "roi", False), ("Payback (months)", payback_py, "payback", True),
                 ("NPV", "n/a" if st.npv is None else st.npv, "npv", True)]
        for label, py, key, money in items:
            ws.cell(r, 1, m["spec"].name), ws.cell(r, 2, label)
            ws.cell(r, 3, _f(py)).number_format = "#,##0.00" if money else "0.000000"
            ws.cell(r, 4, f"={_ref(m, key)}").number_format = "#,##0.00" if money else "0.000000"
            tol = "$B$4" if money else "$B$5"
            ws.cell(r, 5, f'=IF(AND(ISNUMBER(C{r}),ISNUMBER(D{r})),D{r}-C{r},IF(C{r}=D{r},0,"text differs"))')
            ws.cell(r, 6, f'=IF(ISNUMBER(E{r}),IF(ABS(E{r})<={tol},"OK","CHECK"),IF(E{r}=0,"OK","CHECK"))')
            r += 1
    ws.cell(r + 1, 1, "Overall").font = BOLD
    ws.cell(r + 1, 2, f'=IF(COUNTIF(F{first}:F{r - 1},"CHECK")=0,"ALL RECONCILED","CHECK DIFFERENCES")').font = BOLD
    for i, w in enumerate((22, 24, 18, 18, 16, 12), start=1):
        ws.column_dimensions[L(i)].width = w
    return f"Reconciliation!$B${r + 1}"


# ====================================================================== sources
def _sources_sheet(ws, ctx: ExportContext) -> None:
    _title(ws, "Assumptions and source references")
    r = 3
    ws.cell(r, 1, "Assumptions (accepted)").font = BOLD
    _head(ws, r + 1, ["Statement", "Category", "Impact", "Validated by a person", "Origin"])
    r += 2
    for a in ctx.assumptions:
        for j, v in enumerate((a.statement, a.category, a.impact_level, "yes" if a.validated else "no", a.source_type), start=1):
            ws.cell(r, j, v)
        r += 1
    if not ctx.assumptions:
        ws.cell(r, 1, "No accepted assumptions.")
        r += 1
    r += 1
    ws.cell(r, 1, "Evidence behind each accepted item").font = BOLD
    _head(ws, r + 1, ["Item", "Kind", "Origin", "Evidence", "Confidence", "Estimation range", "Sources", "Rationale / assumptions"])
    r += 2
    for x in (*ctx.costs, *ctx.benefits):
        vals = (x.name, "cost" if hasattr(x, "cost_type") else "benefit", x.source_type, (x.evidence_type or "").replace("_", " "), x.confidence, range_text(x),
                source_text(x, ctx.references), x.rationale)
        for j, v in enumerate(vals, start=1):
            ws.cell(r, j, v)
        r += 1
    r += 1
    ws.cell(r, 1, "Reference library rows cited").font = BOLD
    _head(ws, r + 1, ["Library", "Name", "Unit", "Low", "Expected", "High", "Source", "Source reference", "Source date", "URL", "Assumptions", "Confidence", "Verification"])
    r += 2
    for ref in ctx.references.values():
        verification = f"verified (checked by '{ref.verified_by}'; the name is not authenticated)" if ref.verification_status == "verified" else "unverified"
        for j, v in enumerate((ref.library, ref.name, ref.unit, ref.value_low, ref.value_expected, ref.value_high, ref.source_name, ref.source_reference,
                               ref.source_date.isoformat() if ref.source_date else None, ref.source_url, ref.assumptions, ref.confidence, verification), start=1):
            ws.cell(r, j, _f(v))
        r += 1
    if not ctx.references:
        ws.cell(r, 1, "No pricing or benchmark library rows are cited: every value was entered by a user or is an unconfirmed estimate.")
    for i, w in enumerate((46, 18, 18, 18, 14, 40, 60, 50, 14, 30, 50, 12, 36), start=1):
        ws.column_dimensions[L(i)].width = w


# ====================================================================== summary
def _summary_sheet(ws, models, ctx: ExportContext, overall: str) -> None:
    case = ctx.case
    ws["A1"] = case.title
    ws["A1"].font = Font(bold=True, size=16)
    ws["A2"] = ctx.notice
    ws["A2"].font, ws["A2"].fill = Font(bold=True, color="C00000"), WARN_FILL
    ws["A3"] = f"{ctx.status_line} - currency {ctx.currency} - horizon {case.horizon_months} months"
    exp = next(m for m in models if m["spec"].kind == "expected")
    ws["A5"], ws["A5"].font = "Headline results - expected case (formulas)", BOLD
    for i, (label, key, fmt) in enumerate((("Total costs", "total_costs", MONEY), ("Total benefits", "total_benefits", MONEY), ("Net benefit", "net_benefit", MONEY),
                                           ("ROI", "roi", "0.0%"), ("NPV", "npv", MONEY), ("Payback (months)", "payback", "0.00")), start=6):
        ws.cell(i, 1, label)
        c = ws.cell(i, 2, f"={_ref(exp, key)}")
        c.number_format, c.fill = fmt, KPI_FILL
    ws["A13"], ws["B13"] = "Reconciliation with the Python engine", f"={overall}"
    ws["B13"].font = BOLD
    r = 15
    sections = {s["key"]: s for s in ctx.content["sections"]}
    for key in ("executive_summary", "recommendation", "limitations"):
        s = sections.get(key)
        if not s:
            continue
        ws.cell(r, 1, s["title"]).font = BOLD
        r += 1
        for line in [*s["paragraphs"], *[f"- {b}" for b in s["bullets"]]]:
            c = ws.cell(r, 1, line)
            c.alignment = Alignment(wrap_text=True, vertical="top")
            ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=6)
            ws.row_dimensions[r].height = 15 * (len(line) // 110 + 1)
            r += 1
        r += 1
    ws.cell(r, 1, "Colour code: blue on yellow = input cell; black = formula; green = link to another sheet.")
    ws.column_dimensions["A"].width = 44
    for c in "BCDEF":
        ws.column_dimensions[c].width = 22
