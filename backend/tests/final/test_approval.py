"""Interim sign-off: a typed, unverified approver name makes a draft report final and removes the DRAFT label from every export."""
from __future__ import annotations

import io

import pytest
from docx import Document
from openpyxl import load_workbook
from pptx import Presentation

from tests.agents.helpers import accept_all, builder_out, url
from tests.agents.test_agent_runs import analysed_case

pytestmark = pytest.mark.db


def _draft(client, fake_llm):
    case, vol, analysis = analysed_case(client, fake_llm)
    accept_all(client, case["id"], "assumptions")  # approval needs every AI proposal decided
    assert client.post(url(case["id"], "/analysis"), json={}).status_code == 201  # accepting changed the case, so recalculate
    fake_llm.script("output_builder", builder_out)
    r = client.post(url(case["id"], "/reports"), json={"formats": ["md", "pptx", "xlsx", "docx"]})
    assert r.status_code == 202, r.text
    rep = client.get(f"/api/reports/{r.json()['id']}").json()
    assert rep["status"] == "draft", rep.get("error")
    return case, rep


def _approve(client, case, rep, name="Priya Sharma", **extra):
    return client.post(url(case["id"], "/approvals"), json={"report_id": rep["id"], "approver_name": name, **extra})


def test_approving_makes_the_report_final_and_records_an_unverified_name(client, fake_llm):
    case, rep = _draft(client, fake_llm)
    r = _approve(client, case, rep, comment="Figures checked with client finance")
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["report_status"] == "final" and body["approval"]["approver_name"] == "Priya Sharma"
    assert body["approval"]["identity_verified"] is False and "not verified" in body["approval"]["note"]
    assert client.get(f"/api/reports/{rep['id']}").json()["status"] == "final"
    s = client.get(url(case["id"], "/review-status")).json()
    assert s["can_deliver_to_client"] is True and s["approval"]["approver_name"] == "Priya Sharma"
    assert {x["key"]: x for x in s["stages"]}["final_signoff"]["state"] == "done"
    assert client.get(url(case["id"])).json()["status"] == "analysed"  # the case itself is not locked
    assert _approve(client, case, rep).status_code == 409  # already final


def test_a_blank_name_is_refused(client, fake_llm):
    case, rep = _draft(client, fake_llm)
    assert _approve(client, case, rep, name="   ").status_code == 422
    assert client.get(f"/api/reports/{rep['id']}").json()["status"] == "draft"


def test_exports_show_who_approved_and_say_the_name_is_not_verified(client, fake_llm):
    case, rep = _draft(client, fake_llm)
    draft_pptx = client.get(f"/api/reports/{rep['id']}/download", params={"format": "pptx"}).content
    assert any("DRAFT" in sh.text_frame.text for sl in Presentation(io.BytesIO(draft_pptx)).slides for sh in sl.shapes if sh.has_text_frame)
    assert _approve(client, case, rep).status_code == 201
    dl = lambda f: client.get(f"/api/reports/{rep['id']}/download", params={"format": f}).content  # noqa: E731
    texts = [sh.text_frame.text for sl in Presentation(io.BytesIO(dl("pptx"))).slides for sh in sl.shapes if sh.has_text_frame]
    assert any("APPROVED by Priya Sharma" in t and "not verified" in t for t in texts) and not any(t.strip() == "DRAFT" for t in texts)
    assert "APPROVED by Priya Sharma" in load_workbook(io.BytesIO(dl("xlsx")))["Summary"]["A2"].value
    paras = " ".join(p.text for p in Document(io.BytesIO(dl("docx"))).paragraphs)
    assert "APPROVED by Priya Sharma" in paras and "not verified" in paras and "DRAFT - for internal review" not in paras


def test_a_report_cannot_be_approved_while_a_proposal_is_pending(client, fake_llm):
    case, vol, analysis = analysed_case(client, fake_llm)
    fake_llm.script("output_builder", builder_out)
    rid = client.post(url(case["id"], "/reports"), json={"formats": ["md"]}).json()["id"]
    r = _approve(client, case, {"id": rid})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "proposals_pending"


def test_a_report_cannot_be_approved_after_the_case_changed(client, fake_llm):
    case, rep = _draft(client, fake_llm)
    cid = case["id"]
    c = client.get(url(cid)).json()
    assert client.patch(url(cid), json={"title": "Renamed after the report", "expected_revision": c["revision"]}).status_code == 200
    r = _approve(client, case, rep)
    assert r.status_code == 409 and r.json()["detail"]["code"] in ("stale_report", "stale_analysis")
