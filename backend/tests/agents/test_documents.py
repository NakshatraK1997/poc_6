"""Document upload and extraction: untrusted input becomes *proposed* inputs only; the user decides."""
from __future__ import annotations

import io

import pymupdf
from docx import Document

from tests.agents.helpers import make_case, url

EXTRACTED = {"business_problem": "Invoices are triaged by hand.", "current_process": "Clerks read each PDF.", "challenges": None,
             "proposed_solution": "An LLM classifies invoices.", "expected_improvements": "Faster handling.", "available_metrics": "2,000 invoices a month."}


def _pdf(text: str) -> bytes:
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), text)
    return doc.tobytes()


def _docx(text: str) -> bytes:
    buf = io.BytesIO()
    d = Document()
    d.add_paragraph(text)
    d.save(buf)
    return buf.getvalue()


def _upload(client, case_id, name, data):
    return client.post(url(case_id, "/documents"), files={"file": (name, data)})


def _inputs(client, case_id):
    return client.get(url(case_id, "/inputs")).json()["items"]


def test_txt_upload_creates_document_and_proposed_fields(client, fake_llm):
    case = make_case(client)
    fake_llm.script("document_extractor", EXTRACTED)
    r = _upload(client, case["id"], "brief.txt", b"We triage invoices by hand. 2,000 a month.")
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["document"]["status"] == "extracted" and body["document"]["filename"] == "brief.txt"
    assert body["missing"] == ["challenges"]
    rows = {i["key"]: i for i in _inputs(client, case["id"])}
    assert rows["document_1"]["status"] == "accepted" and rows["document_1"]["value_text"] == "brief.txt"
    field = rows["extract_business_problem"]
    assert field["status"] == "proposed" and field["source_type"] == "agent" and field["source_refs"][0]["type"] == "document"
    assert "extract_challenges" not in rows  # missing information is never invented


def test_pdf_and_docx_are_read(client, fake_llm):
    case = make_case(client)
    fake_llm.script("document_extractor", EXTRACTED, EXTRACTED)
    assert _upload(client, case["id"], "a.pdf", _pdf("Invoice triage problem")).status_code == 201
    assert "Invoice triage problem" in fake_llm.calls[0][2]
    assert _upload(client, case["id"], "b.docx", _docx("Docx content here")).status_code == 201
    assert "Docx content here" in fake_llm.calls[1][2]
    keys = [i["key"] for i in _inputs(client, case["id"])]
    assert "document_1" in keys and "document_2" in keys


def test_reupload_supersedes_earlier_extraction(client, fake_llm):
    case = make_case(client)
    fake_llm.script("document_extractor", EXTRACTED, {**EXTRACTED, "business_problem": "New problem."})
    _upload(client, case["id"], "a.txt", b"first")
    _upload(client, case["id"], "b.txt", b"second")
    live = [i for i in _inputs(client, case["id"]) if i["key"] == "extract_business_problem" and i["status"] != "rejected"]
    assert [i["value_text"] for i in live] == ["New problem."]


def test_rejects_unsupported_empty_and_corrupt_files(client, fake_llm):
    case = make_case(client)
    assert _upload(client, case["id"], "x.exe", b"MZ").json()["detail"]["code"] == "document.unsupported_type"
    assert _upload(client, case["id"], "x.txt", b"").json()["detail"]["code"] == "document.empty"
    assert _upload(client, case["id"], "x.pdf", b"not a pdf").json()["detail"]["code"] == "document.unreadable"
    assert _upload(client, case["id"], "x.docx", b"PKbroken").json()["detail"]["code"] == "document.unreadable"
    assert fake_llm.calls == []


def test_extraction_failure_still_records_document(client, fake_llm):
    case = make_case(client)
    fake_llm.script("document_extractor", "not json", "still not json")
    r = _upload(client, case["id"], "a.txt", b"hello")
    assert r.status_code == 201
    assert r.json()["document"]["status"] == "failed" and r.json()["extracted"] == []
    assert len(r.json()["missing"]) == 6


def test_oversized_file_is_refused(client, fake_llm, monkeypatch):
    from app.services import document_service
    monkeypatch.setattr(document_service, "MAX_BYTES", 10)
    case = make_case(client)
    r = _upload(client, case["id"], "a.txt", b"x" * 50)
    assert r.status_code == 413 and r.json()["detail"]["code"] == "document.too_large"


def test_proposed_fields_reach_agents_only_after_the_user_accepts(client, fake_llm):
    from app.agents import REGISTRY
    from app.config import get_settings
    from app.services import agent_context

    def agent_keys(case_id):
        with client.app_.state.session_factory() as session:
            snap, _ = agent_context.build_snapshot(session, case_id, "scoper", get_settings())
        return {i["key"] for i in snap["inputs"]}

    assert "scoper" in REGISTRY
    case = make_case(client)
    fake_llm.script("document_extractor", EXTRACTED)
    _upload(client, case["id"], "a.txt", b"hello")
    import uuid
    cid = uuid.UUID(case["id"])
    assert "extract_business_problem" not in agent_keys(cid)
    field = next(i for i in _inputs(client, case["id"]) if i["key"] == "extract_business_problem")
    r = client.patch(url(case["id"], f"/inputs/{field['id']}"), json={"status": "accepted", "value_text": "Edited by user.",
                                                                     "expected_revision": client.get(url(case["id"])).json()["revision"]})
    assert r.status_code == 200, r.text
    assert r.json()["user_edited"] is True
    assert "extract_business_problem" in agent_keys(cid)


def test_document_to_report_end_to_end(client, fake_llm):
    """Upload -> confirm -> the five agents (with both human checkpoints) -> engine -> draft report with PPTX and XLSX downloads."""
    from tests.agents.helpers import accept_all, rev
    from tests.agents.test_pipeline import pipe, script_all, start

    case = make_case(client)
    cid = case["id"]
    fake_llm.script("document_extractor", EXTRACTED)
    assert _upload(client, cid, "brief.txt", b"We triage 2,000 invoices a month by hand.").status_code == 201
    for f in [i for i in _inputs(client, cid) if i["key"].startswith("extract_")]:  # the user confirms each field
        assert client.patch(url(cid, f"/inputs/{f['id']}"), json={"status": "accepted", "expected_revision": rev(client, cid)}).status_code == 200
    vol = client.post(url(cid, "/inputs"), json={"category": "volume", "key": "monthly_volume", "label": "Monthly volume", "value_numeric": "2000",
                                                 "unit": "cases/month", "expected_revision": rev(client, cid)}).json()
    script_all(fake_llm, vol["id"])
    pid = start(client, cid)
    assert pipe(client, pid)["awaiting"] == "scope_review"
    assert "Invoices are triaged by hand." in next(u for a, _, u in fake_llm.calls if a == "scoper")  # the confirmed narrative reached the Scoper
    client.post(f"/api/pipeline-runs/{pid}/resume", json={})
    assert pipe(client, pid)["awaiting"] == "item_review"
    for coll in ("cost-items", "benefit-items", "assumptions"):
        accept_all(client, cid, coll)
    client.post(f"/api/pipeline-runs/{pid}/resume", json={})
    p = pipe(client, pid)
    if p["awaiting"] == "risk_review":
        for coll in ("risks", "scenarios"):
            accept_all(client, cid, coll)
        client.post(f"/api/pipeline-runs/{pid}/resume", json={})
    analysis = client.post(url(cid, "/analysis"), json={}).json()
    expected = next(s for s in analysis["scenarios"] if s["kind"] == "expected")
    assert analysis["analysis_scope"] == "combined" and expected["run_rate"]["annual_savings"] and expected["roi"] is not None
    r = client.post(url(cid, "/reports"), json={"formats": ["json", "md", "pptx", "xlsx"], "include_narrative": False})
    assert r.status_code in (201, 202), r.text[:300]
    rep = client.get(f"/api/reports/{r.json()['id']}").json()
    assert rep["status"] == "draft" and {"pptx", "xlsx"} <= set(rep["formats_generated"])
    for fmt in ("pptx", "xlsx"):
        d = client.get(f"/api/reports/{rep['id']}/download", params={"format": fmt})
        assert d.status_code == 200 and d.content[:2] == b"PK"
    assert client.post(f"/api/reports/{rep['id']}/finalize").status_code in (403, 409, 422)  # the legacy finalize path still needs an approved case; sign-off goes through /approvals
