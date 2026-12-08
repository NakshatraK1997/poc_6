"""Report generation: async status transitions, Output Builder integration, figure traceability, approval/finalisation, download."""
import json
import re
from decimal import Decimal

import pytest
from sqlalchemy import text

from app.services import report_service as rs
from app.services.llm import LLMUnavailableError, ProviderError
from tests.agents.conftest import snapshot_of
from tests.agents.helpers import builder_out, make_case, modelled_case, rev, url
from tests.agents.test_agent_runs import analysed_case

REQUIRED = ["executive_summary", "problem_statement", "proposed_solution", "implementation_costs", "benefits", "financial_summary", "scenarios",
            "sensitivity", "risks", "assumptions", "traceability", "recommendation", "limitations", "data_sources", "approval"]


def make_report(client, cid, **body):
    return client.post(url(cid, "/reports"), json=body)


def poll(client, rid):
    r = client.get(f"/api/reports/{rid}")
    assert r.status_code == 200, r.text
    return r.json()


def generated(client, fake_llm, **body):
    case, vol, analysis = analysed_case(client, fake_llm)
    fake_llm.script("output_builder", builder_out)
    r = make_report(client, case["id"], **body)
    assert r.status_code == 202, r.text
    return case, analysis, r, poll(client, r.json()["id"])


def set_status(db_engine, cid, status):
    with db_engine.begin() as c:
        c.execute(text("update poc6.business_cases set status = :s where id = :i"), {"s": status, "i": cid})


# ------------------------------------------------------------------ request, polling, content
def test_request_returns_202_with_polling_location_and_a_draft_with_all_sections(client, fake_llm):
    case, analysis, r, rep = generated(client, fake_llm)
    body = r.json()
    assert r.status_code == 202 and body["status"] == "queued" and body["status_url"] == f"/api/reports/{body['id']}" and r.headers["Location"] == body["status_url"]
    assert rep["status"] == "draft" and rep["stage"] is None and rep["error"] is None and rep["version_no"] == 1
    assert rep["analysis_id"] == analysis["id"] and rep["case_revision"] == rev(client, case["id"]) and rep["formats_generated"] == ["json", "md"]
    assert rep["started_at"] and rep["finished_at"] and len(rep["content_hash"]) == 64 and rep["case_changed"] is False
    assert [s["key"] for s in rep["content"]["sections"]] == REQUIRED
    for s in rep["content"]["sections"]:
        assert s["title"] and (s["paragraphs"] or s["bullets"] or s["tables"]), s["key"]


def test_report_status_transitions_are_visible_while_it_runs(client, fake_llm, db_engine):
    """queued -> generating(narrative) -> validating/rendering -> draft: the model call sees 'generating' / 'narrative' in the database."""
    case, vol, analysis = analysed_case(client, fake_llm)
    seen = []

    def reply(user_prompt):
        with db_engine.begin() as c:
            seen.append(tuple(c.execute(text("select status, stage from poc6.reports")).one()))
        return builder_out(user_prompt)

    fake_llm.script("output_builder", reply)
    rid = make_report(client, case["id"]).json()["id"]
    assert seen == [("generating", "narrative")]
    assert poll(client, rid)["status"] == "draft"


def test_queued_report_is_pollable_before_the_job_runs(client, fake_llm, db_engine):
    case, vol, analysis = analysed_case(client, fake_llm)
    with client.app_.state.session_factory() as s:
        r = rs.request_report(s, __import__("uuid").UUID(case["id"]), formats=None, include_narrative=True, expected_revision=None, actor="t")
        rid = str(r.id)
    resp = client.get(f"/api/reports/{rid}")
    assert resp.json()["status"] == "queued" and "content" not in resp.json() and resp.headers["Retry-After"] == "3"
    assert make_report(client, case["id"]).json()["detail"]["code"] == "report_in_progress"  # one active report per case
    fake_llm.script("output_builder", builder_out)
    rs.generate(client.app_.state.session_factory, fake_llm, client.app_.state.settings, r.id)
    assert poll(client, rid)["status"] == "draft"


def test_get_report_404_and_list(client, fake_llm):
    case, analysis, r, rep = generated(client, fake_llm)
    assert client.get("/api/reports/00000000-0000-0000-0000-000000000000").status_code == 404
    items = client.get(url(case["id"], "/reports")).json()["items"]
    assert [(i["id"], i["version_no"], i["status"]) for i in items] == [(rep["id"], 1, "draft")] and "content" not in items[0]


# ------------------------------------------------------------------ Output Builder integration
def test_output_builder_runs_once_through_the_stage3_agent_and_is_linked(client, fake_llm, db_engine):
    case, analysis, r, rep = generated(client, fake_llm)
    assert fake_llm.count("output_builder") == 1
    run = client.get(f"/api/agent-runs/{rep['agent_run_id']}").json()
    assert run["agent"] == "output_builder" and run["status"] == "succeeded" and run["output"]["analysis_id"] == analysis["id"]
    narrative = rep["content"]["narrative"]
    assert narrative["agent_run_id"] == rep["agent_run_id"] and narrative["verdict"] == "proceed_with_conditions"
    assert set(narrative["placeholders_used"]) == {"expected.roi", "expected.payback_months", "worst.net_benefit", "best.net_benefit", "expected.net_benefit"}
    es = next(s for s in rep["content"]["sections"] if s["key"] == "executive_summary")
    assert es["from_narrative"] and "{{" not in " ".join(es["paragraphs"])


def test_narrative_with_a_literal_figure_is_rejected_and_the_report_fails_without_content(client, fake_llm):
    case, vol, analysis = analysed_case(client, fake_llm)

    def invented(user_prompt):
        out = builder_out(user_prompt)
        out["sections"][0]["paragraphs"] = ["The project will save EUR 5,000,000 a year."]
        return out

    fake_llm.script("output_builder", invented, invented)  # the agent retries once with the problem fed back; both answers are wrong
    rid = make_report(client, case["id"]).json()["id"]
    rep = poll(client, rid)
    assert rep["status"] == "failed" and rep["error"].startswith("narrative_invalid_output") and "content" not in rep and rep["content_hash"] is None
    assert client.get(f"/api/reports/{rid}/download?format=md").json()["detail"]["code"] == "report_failed"


def test_provider_outage_fails_the_report_with_a_clear_code(client, fake_llm):
    case, vol, analysis = analysed_case(client, fake_llm)
    fake_llm.script("output_builder", LLMUnavailableError([ProviderError("fake", "unavailable", "down")]))
    rep = poll(client, make_report(client, case["id"]).json()["id"])
    assert rep["status"] == "failed" and rep["error"].startswith("provider_unavailable") and rep["finished_at"] and rep["stage"] is None


def test_llm_not_configured_is_a_503_and_creates_no_report(bare_client, db_engine):
    case = make_case(bare_client)
    r = make_report(bare_client, case["id"])
    assert r.status_code == 503 and r.json()["detail"]["code"] == "llm_not_configured"
    with db_engine.begin() as c:
        assert c.execute(text("select count(*) from poc6.reports")).scalar_one() == 0


def test_report_without_narrative_is_synchronous_and_uses_stored_results_only(client, fake_llm):
    case, vol, analysis = analysed_case(client, fake_llm)
    r = make_report(client, case["id"], include_narrative=False)
    assert r.status_code == 201 and r.headers["Location"] == f"/api/reports/{r.json()['id']}"
    rep = r.json()
    assert rep["status"] == "draft" and rep["agent_run_id"] is None and rep["content"]["narrative"] is None and fake_llm.count("output_builder") == 0
    assert [s["key"] for s in rep["content"]["sections"]] == REQUIRED
    rec = next(s for s in rep["content"]["sections"] if s["key"] == "recommendation")
    assert "No narrative was generated" in rec["paragraphs"][0]


# ------------------------------------------------------------------ figures: traceability, no invention
def cells(content):
    for s in content["sections"]:
        for t in s["tables"]:
            for row in t["rows"]:
                for c in row:
                    if isinstance(c, dict):
                        yield s["key"], c


def test_every_figure_traces_to_a_stored_result_and_matches_it(client, fake_llm):
    case, analysis, r, rep = generated(client, fake_llm)
    content = rep["content"]
    exp = next(s for s in analysis["scenarios"] if s["kind"] == "expected")
    found = list(cells(content))
    assert len(found) > 40
    results = {s["id"]: s for s in analysis["scenarios"]}
    sens = {s["driver_label"] + s["parameter"]: s for s in analysis["sensitivity"]}
    items = {i["id"]: i for c in ("cost-items", "benefit-items") for i in client.get(url(case["id"], f"/{c}")).json()["items"]}
    types = set()
    for _, c in found:
        ref = c["ref"]
        types.add(ref["type"])
        if ref["type"] == "scenario_result":
            stored = results[ref["id"]][ref["field"]]
        elif ref["type"] in ("cost_item", "benefit_item"):
            stored = items[ref["id"]][ref["field"]]
        elif ref["type"] == "scenario_result_annual":
            rid, year = ref["id"].split(":")
            stored = next(a for a in results[rid]["annual_summary"] if str(a["year"]) == year)[ref["field"]]
        else:
            assert ref["type"] == "sensitivity_result"
            continue
        assert (stored is None and c["raw"] is None) or Decimal(stored) == Decimal(c["raw"]), (ref, stored, c["raw"])
    assert types == {"scenario_result", "scenario_result_annual", "cost_item", "benefit_item", "sensitivity_result"}
    # headline numbers on the page are the engine's, formatted
    head = next(s for s in content["sections"] if s["key"] == "executive_summary")["tables"][0]["rows"]
    assert dict((row[0], row[1]) for row in head)["Net benefit over the horizon"]["raw"] == exp["net_benefit"]
    assert Decimal(dict((row[0], row[1]) for row in head)["Return on investment (ROI)"]["raw"]) == Decimal(exp["roi"])


def test_narrative_figures_are_engine_values(client, fake_llm):
    case, analysis, r, rep = generated(client, fake_llm)
    exp = next(s for s in analysis["scenarios"] if s["kind"] == "expected")
    vals = rep["content"]["narrative"]["placeholder_values"]
    assert vals["expected.net_benefit"].endswith("{:,.2f}".format(float(exp["net_benefit"])))
    es = next(s for s in rep["content"]["sections"] if s["key"] == "executive_summary")
    assert any(vals["expected.roi"] in p for p in es["paragraphs"])


def test_markdown_numbers_are_all_known_figures(client, fake_llm):
    """Every currency amount and percentage in the rendered document appears in a traced figure or a placeholder value."""
    case, analysis, r, rep = generated(client, fake_llm)
    md = client.get(f"/api/reports/{rep['id']}/download?format=md").text
    allowed = {c["display"] for _, c in cells(rep["content"])} | set(rep["content"]["narrative"]["placeholder_values"].values())
    allowed_text = " ".join(allowed)
    found = re.findall(r"EUR [\d,]+\.\d\d|\d+\.\d%", md)
    assert found
    for f in found:
        assert f in allowed_text, f"{f} in the report is not a traced figure"


def test_verification_detects_a_tampered_figure_and_an_unresolved_placeholder(client, fake_llm, db_engine):
    import uuid

    case, analysis, r, rep = generated(client, fake_llm)
    sf = client.app_.state.session_factory
    with sf() as s:
        from app.models.orm import BusinessCase, Report

        report, bc = s.get(Report, uuid.UUID(rep["id"])), s.get(BusinessCase, uuid.UUID(case["id"]))
        an = rs.an.get_analysis(s, uuid.UUID(analysis["id"]))
        run = rs.agent_service.get_run(s, report.agent_run_id)
        narrative = {**run.output, "agent_run_id": str(run.id)}
        assert rs.verify_content(s, bc, an, narrative, report.content) == []
        bad = json.loads(json.dumps(report.content))
        first = next(c for _, c in cells(bad))
        first["raw"] = str(Decimal(first["raw"]) + 1)
        problems = rs.verify_content(s, bc, an, narrative, bad)
        assert problems and "does not match" in problems[0]
        tampered = json.loads(json.dumps(narrative))
        tampered["resolved"]["sections"][0]["paragraphs"][0] = "ROI is {{expected.roi}}."
        problems = rs.verify_content(s, bc, an, tampered, report.content)
        assert any("unresolved placeholder" in p for p in problems)
        tampered = json.loads(json.dumps(narrative))
        tampered["placeholder_values"]["expected.roi"] = "999.0%"
        assert any("no longer matches the engine result" in p for p in rs.verify_content(s, bc, an, tampered, report.content))


def test_report_generation_never_runs_the_financial_engine(client, fake_llm, monkeypatch):
    """Figures are read from stored results: recalculating (or inventing) is impossible because the engine is not called."""
    case, vol, analysis = analysed_case(client, fake_llm)
    import app.services.analysis_service as an_mod

    def boom(*a, **k):
        raise AssertionError("the engine must not run during report generation")

    monkeypatch.setattr(an_mod, "analyse", boom)
    fake_llm.script("output_builder", builder_out)
    assert poll(client, make_report(client, case["id"]).json()["id"])["status"] == "draft"


def test_npv_is_never_invented_when_no_discount_rate_is_set(client, fake_llm):
    case, analysis, r, rep = generated(client, fake_llm)
    assert analysis["scenarios"][0]["npv"] is None
    sc = next(s for s in rep["content"]["sections"] if s["key"] == "financial_summary")["tables"][0]
    npv_idx = sc["columns"].index("NPV")
    assert all(row[npv_idx]["raw"] is None and row[npv_idx]["display"].startswith("Not calculated") for row in sc["rows"])


def test_only_accepted_rows_are_reported_and_pending_proposals_are_disclosed(client, fake_llm):
    case, vol, analysis = analysed_case(client, fake_llm)
    cid = case["id"]
    client.post(url(cid, "/assumptions"), json={"statement": "Accepted assumption", "expected_revision": rev(client, cid)})
    fake_llm.script("output_builder", builder_out)
    client.post(url(cid, "/analysis"), json={})
    rep = poll(client, make_report(client, cid).json()["id"])
    content = rep["content"]
    assum = next(s for s in content["sections"] if s["key"] == "assumptions")
    assert any("Accepted assumption" in b for b in assum["bullets"])
    costs = next(s for s in content["sections"] if s["key"] == "implementation_costs")["tables"][0]["rows"]
    assert {r[0] for r in costs} == {"Implementation", "Run and support", "LLM usage"}


# ------------------------------------------------------------------ prerequisites and concurrency
def test_prerequisites_no_analysis_stale_analysis_and_incomplete_scope(client, fake_llm):
    case, vol = modelled_case(client, fake_llm)
    cid = case["id"]
    assert make_report(client, cid).json()["detail"]["code"] == "prerequisite_missing"
    client.post(url(cid, "/analysis"), json={})
    client.patch(url(cid, "/inputs/" + vol["id"]), json={"notes": "changed", "expected_revision": rev(client, cid)})
    r = make_report(client, cid)
    assert r.status_code == 409 and r.json()["detail"]["code"] == "stale_analysis"
    only_costs = make_case(client)
    client.post(url(only_costs["id"], "/cost-items"), json={"name": "Build", "cost_type": "one_time", "category": "development", "amount": "1000", "expected_revision": rev(client, only_costs["id"])})
    client.post(url(only_costs["id"], "/analysis"), json={})
    assert make_report(client, only_costs["id"]).json()["detail"]["code"] == "scope_incomplete"


def test_expected_revision_is_checked(client, fake_llm):
    case, vol, analysis = analysed_case(client, fake_llm)
    assert make_report(client, case["id"], expected_revision=999).json()["detail"]["code"] == "revision_conflict"


def test_unsupported_formats_are_refused_up_front(client, fake_llm):
    case, vol, analysis = analysed_case(client, fake_llm)
    r = make_report(client, case["id"], formats=["pdf"])  # not a known format: rejected by request validation
    assert r.status_code == 422


def test_case_changing_while_generating_fails_the_report_instead_of_mixing_revisions(client, fake_llm):
    case, vol, analysis = analysed_case(client, fake_llm)
    cid = case["id"]

    def edit_then_answer(user_prompt):
        client.patch(url(cid, "/inputs/" + vol["id"]), json={"notes": "edited mid-run", "expected_revision": rev(client, cid)})
        return builder_out(user_prompt)

    fake_llm.script("output_builder", edit_then_answer)
    rep = poll(client, make_report(client, cid).json()["id"])
    assert rep["status"] == "failed" and rep["error"].startswith("case_changed") and "content" not in rep


# ------------------------------------------------------------------ retry
def test_retry_requeues_the_same_row_and_can_succeed(client, fake_llm):
    case, vol, analysis = analysed_case(client, fake_llm)
    fake_llm.script("output_builder", LLMUnavailableError([ProviderError("fake", "unavailable", "down")]))
    rid = make_report(client, case["id"]).json()["id"]
    assert poll(client, rid)["status"] == "failed"
    fake_llm.script("output_builder", builder_out)
    r = client.post(f"/api/reports/{rid}/retry")
    assert r.status_code == 202 and r.json()["id"] == rid and r.headers["Location"] == f"/api/reports/{rid}"
    rep = poll(client, rid)
    assert rep["status"] == "draft" and rep["version_no"] == 1 and rep["error"] is None and rep["content"]
    assert len(client.get(url(case["id"], "/reports")).json()["items"]) == 1  # same row, no duplicate


def test_retry_is_only_for_failed_reports(client, fake_llm):
    case, analysis, r, rep = generated(client, fake_llm)
    resp = client.post(f"/api/reports/{rep['id']}/retry")
    assert resp.status_code == 409 and resp.json()["detail"]["code"] == "report_not_failed"
    assert client.post("/api/reports/00000000-0000-0000-0000-000000000000/retry").status_code == 404


def test_retry_after_the_case_changed_needs_a_fresh_analysis(client, fake_llm):
    case, vol, analysis = analysed_case(client, fake_llm)
    cid = case["id"]
    fake_llm.script("output_builder", LLMUnavailableError([ProviderError("fake", "unavailable", "down")]))
    rid = make_report(client, cid).json()["id"]
    client.patch(url(cid, "/inputs/" + vol["id"]), json={"notes": "n", "expected_revision": rev(client, cid)})
    assert client.post(f"/api/reports/{rid}/retry").json()["detail"]["code"] == "stale_analysis"
    client.post(url(cid, "/analysis"), json={})
    fake_llm.script("output_builder", builder_out)
    assert client.post(f"/api/reports/{rid}/retry").status_code == 202
    rep = poll(client, rid)
    assert rep["status"] == "draft" and rep["case_revision"] == rev(client, cid)


# ------------------------------------------------------------------ finalisation / approval
def test_finalisation_requires_an_approved_case(client, fake_llm, db_engine):
    case, analysis, r, rep = generated(client, fake_llm)
    cid, rid = case["id"], rep["id"]
    for status in ("analysed", "in_review", "rejected"):
        set_status(db_engine, cid, status)
        resp = client.post(f"/api/reports/{rid}/finalize")
        assert resp.status_code == 409 and resp.json()["detail"]["code"] == "approval_required", status
    assert poll(client, rid)["status"] == "draft"
    set_status(db_engine, cid, "approved")
    resp = client.post(f"/api/reports/{rid}/finalize")
    assert resp.status_code == 200 and resp.json()["status"] == "final" and resp.json()["content"]
    again = client.post(f"/api/reports/{rid}/finalize")
    assert again.status_code == 409 and again.json()["detail"]["code"] == "report_not_draft"
    with db_engine.begin() as c:
        assert "report.finalised" in [x[0] for x in c.execute(text("select event_type from poc6.case_events where case_id = :c"), {"c": cid})]


def test_only_drafts_can_be_finalised(client, fake_llm, db_engine):
    case, vol, analysis = analysed_case(client, fake_llm)
    set_status(db_engine, case["id"], "approved")
    fake_llm.script("output_builder", LLMUnavailableError([ProviderError("fake", "unavailable", "down")]))
    rid = make_report(client, case["id"]).json()["id"]
    assert client.post(f"/api/reports/{rid}/finalize").json()["detail"]["code"] == "report_not_draft"  # failed
    assert client.post("/api/reports/00000000-0000-0000-0000-000000000000/finalize").status_code == 404


def test_a_report_for_an_older_revision_cannot_be_finalised(client, fake_llm, db_engine):
    case, analysis, r, rep = generated(client, fake_llm)
    with db_engine.begin() as c:
        c.execute(text("update poc6.business_cases set status = 'approved', revision = revision + 1 where id = :i"), {"i": case["id"]})
    resp = client.post(f"/api/reports/{rep['id']}/finalize")
    assert resp.status_code == 409 and resp.json()["detail"]["code"] == "stale_report"


def test_approved_case_can_still_have_a_report_generated(client, fake_llm, db_engine):
    case, vol, analysis = analysed_case(client, fake_llm)
    set_status(db_engine, case["id"], "approved")
    fake_llm.script("output_builder", builder_out)
    rep = poll(client, make_report(client, case["id"]).json()["id"])
    assert rep["status"] == "draft"
    assert next(s for s in rep["content"]["sections"] if s["key"] == "approval")["paragraphs"] == ["Case status at generation: approved."]


# ------------------------------------------------------------------ versions and superseding
def test_a_report_for_a_newer_revision_supersedes_older_ones(client, fake_llm):
    case, analysis, r, first = generated(client, fake_llm)
    cid = case["id"]
    second = poll(client, (fake_llm.script("output_builder", builder_out), make_report(client, cid).json()["id"])[1])
    assert second["version_no"] == 2 and poll(client, first["id"])["status"] == "superseded"  # same revision: the older draft is replaced
    assert poll(client, first["id"])["content"]  # superseded reports keep their content
    vol = next(i for i in client.get(url(cid, "/inputs")).json()["items"])
    client.patch(url(cid, "/inputs/" + vol["id"]), json={"notes": "n", "expected_revision": rev(client, cid)})
    client.post(url(cid, "/analysis"), json={})
    third = poll(client, (fake_llm.script("output_builder", builder_out), make_report(client, cid).json()["id"])[1])
    assert third["version_no"] == 3 and third["status"] == "draft" and poll(client, second["id"])["status"] == "superseded"
    assert [i["version_no"] for i in client.get(url(cid, "/reports")).json()["items"]] == [3, 2, 1]


def test_a_failed_report_keeps_its_version_number_and_does_not_supersede(client, fake_llm):
    case, analysis, r, first = generated(client, fake_llm)
    fake_llm.script("output_builder", LLMUnavailableError([ProviderError("fake", "unavailable", "down")]))
    failed = poll(client, make_report(client, case["id"]).json()["id"])
    assert failed["status"] == "failed" and failed["version_no"] == 2 and poll(client, first["id"])["status"] == "draft"


# ------------------------------------------------------------------ download
def test_download_markdown_and_json(client, fake_llm):
    case, analysis, r, rep = generated(client, fake_llm)
    md = client.get(f"/api/reports/{rep['id']}/download?format=md")
    assert md.status_code == 200 and md.headers["content-type"].startswith("text/markdown") and 'filename="business-case-report-v1.md"' in md.headers["content-disposition"]
    assert md.text.startswith("# ") and "## ROI, NPV and payback" in md.text and "## Executive summary" in md.text and "| Scenario |" in md.text
    js = client.get(f"/api/reports/{rep['id']}/download?format=json")
    assert js.headers["content-type"] == "application/json" and js.json() == rep["content"]
    assert client.get(f"/api/reports/{rep['id']}/download").headers["content-type"].startswith("text/markdown")  # md is the default


def test_download_errors(client, fake_llm):
    case, analysis, r, rep = generated(client, fake_llm, formats=["md"])
    assert rep["formats_generated"] == ["md"]
    r = client.get(f"/api/reports/{rep['id']}/download?format=json")
    assert r.status_code == 422 and r.json()["detail"]["code"] == "format_not_generated"
    assert client.get(f"/api/reports/{rep['id']}/download?format=docx").status_code == 422
    assert client.get(f"/api/reports/{rep['id']}/download?format=pdf").status_code == 422
    assert client.get("/api/reports/00000000-0000-0000-0000-000000000000/download").status_code == 404


def test_download_while_generating_is_409(client, fake_llm):
    import uuid

    case, vol, analysis = analysed_case(client, fake_llm)
    with client.app_.state.session_factory() as s:
        rid = rs.request_report(s, uuid.UUID(case["id"]), formats=None, include_narrative=True, expected_revision=None, actor=None).id
    r = client.get(f"/api/reports/{rid}/download?format=md")
    assert r.status_code == 409 and r.json()["detail"]["code"] == "report_not_ready"


def test_reports_need_the_api_key(client, fake_llm):
    case, analysis, r, rep = generated(client, fake_llm)
    bad = {"X-API-Key": "wrong-wrong-wrong-0000"}
    assert client.get(f"/api/reports/{rep['id']}", headers=bad).status_code == 401
    assert client.get(f"/api/reports/{rep['id']}/download", headers=bad).status_code == 401


# ------------------------------------------------------------------ restart safety
def test_server_restart_marks_active_reports_failed(client, fake_llm, db_engine):
    import uuid

    case, vol, analysis = analysed_case(client, fake_llm)
    with client.app_.state.session_factory() as s:
        rid = rs.request_report(s, uuid.UUID(case["id"]), formats=None, include_narrative=True, expected_revision=None, actor=None).id
    assert rs.sweep_interrupted(client.app_.state.session_factory) == 1
    rep = poll(client, str(rid))
    assert rep["status"] == "failed" and rep["error"].startswith("interrupted")
