"""A fake POC 4 server (httpx.MockTransport) serving responses shaped like the real POC 4 API (D:\\POC_4/backend/app/routers)."""
from __future__ import annotations

import copy

import httpx

from app.adapters.poc4 import Poc4Client

BASE = "http://poc4.test"
AID = "11111111-1111-1111-1111-111111111111"
DID = "22222222-2222-2222-2222-222222222222"


def analysis() -> dict:
    return {"id": AID, "document_id": DID, "created_at": "2026-01-01T10:00:00Z", "process": {
        "title": "Supplier invoice handling", "summary": "Invoices are keyed in and approved by hand.",
        "steps": [
            {"id": "s1", "name": "Receive invoice", "type": "start", "description": "Invoice arrives by email.", "role": "AP clerk", "duration": "2 days", "inputs": [], "outputs": []},
            {"id": "s2", "name": "Key into ERP", "type": "process", "description": "Manual data entry.", "role": "AP clerk", "duration": "15 minutes", "inputs": [], "outputs": []},
            {"id": "s3", "name": "Pay", "type": "end", "description": None, "role": None, "duration": None, "inputs": [], "outputs": []}],
        "decisions": [], "connections": [], "start_step_id": "s1", "end_step_ids": ["s3"], "assumptions": [], "missing_information": []}}


def stage3() -> dict:
    return {"analysis_id": AID, "updated_at": "2026-01-02T10:00:00Z",
            "bottlenecks": {"summary": None, "findings": [
                {"id": "f1", "step_ids": ["s2"], "category": "manual_task", "title": "Manual keying", "description": "Clerks retype every invoice.",
                 "reasoning": "SOP says all fields are keyed.", "impact": "Slow and error prone.", "severity": "high", "confidence": "medium",
                 "evidence_type": "document_supported", "evidence": "all fields are keyed by hand"}]},
            "opportunities": {"opportunities": [
                {"id": "o1", "step_ids": ["s2"], "finding_ids": ["f1"], "type": "automation", "title": "Automate invoice capture",
                 "description": "Extract invoice fields automatically.", "reasoning": "Removes keying.", "expected_benefit": "Much faster handling and fewer errors",
                 "risks": ["Poor scans"], "human_review_required": True, "human_review_notes": "Check scan quality", "status": "accepted", "edited": False},
                {"id": "o2", "step_ids": ["s1"], "finding_ids": [], "type": "ai_assisted", "title": "Triage inbox", "description": "Sort the mailbox.",
                 "reasoning": "r", "expected_benefit": "Less waiting", "risks": [], "human_review_required": True, "human_review_notes": "n", "status": "pending", "edited": False}]}}


def _scenario(name: str, t: float, e: float, saved: float) -> dict:
    return {"scenario": name, "summary": f"{name} view", "time_impact": "medium", "effort_impact": "medium", "efficiency_impact": "medium",
            "time_reduction_pct": t, "effort_reduction_pct": e, "reasoning": "AI assumption", "assumptions": ["Scans are legible"], "confidence": "medium",
            "quantified": None, "savings": {"time_reduction_pct": t, "effort_reduction_pct": e, "monthly_cost_saved": saved, "monthly_time_saved_hours": 100.0}}


def stage4() -> dict:
    return {"analysis_id": AID, "stale": False, "updated_at": "2026-01-03T10:00:00Z", "future_state": None, "summary": None,
            "simulation": {"is_estimate": True, "ai_generated": True, "label": "AI-generated estimate", "overview": "o", "accepted_opportunity_ids": ["o1"],
                           "steps_affected": ["s2"], "recommendations": [], "steps": [], "unavailable": [], "opportunities_fingerprint": "fp123",
                           "inputs": {"monthly_volume": 2000, "time_minutes_per_case": 30, "effort_minutes_per_case": 20, "labour_cost_per_hour": 40},
                           "scenarios": [_scenario("conservative", 10, 8, 4000), _scenario("expected", 35, 30, 14000), _scenario("optimistic", 60, 55, 24000)]}}


class FakePoc4:
    """Routes -> (status, json | Exception | callable). Records every request so tests can prove POC 4 is only read."""

    def __init__(self) -> None:
        self.routes: dict[str, object] = {
            "/api/documents": [{"id": DID, "filename": "invoice-sop.pdf", "mime_type": "application/pdf", "size_bytes": 100, "status": "ready", "created_at": "2026-01-01T09:00:00Z"}],
            f"/api/documents/{DID}/analysis": analysis(),
            f"/api/analyses/{AID}": analysis(),
            f"/api/analyses/{AID}/stage3": stage3(),
            f"/api/analyses/{AID}/stage4": stage4()}
        self.calls: list[tuple[str, str]] = []
        self.sleeps: list[float] = []

    def set(self, path: str, value: object) -> "FakePoc4":
        self.routes[path] = value
        return self

    def edit(self, path: str):
        """Deep copy of a route's JSON, to modify and set back."""
        return copy.deepcopy(self.routes[path])

    def _handle(self, request: httpx.Request) -> httpx.Response:
        self.calls.append((request.method, request.url.path))
        value = self.routes.get(request.url.path)
        if value is None:
            return httpx.Response(404, json={"detail": "not found"})
        if isinstance(value, list) and value and isinstance(value[0], Exception):
            exc = value.pop(0) if len(value) > 1 else value[0]
            raise exc
        if isinstance(value, list) and value and isinstance(value[0], tuple):  # sequence of (status, body) answers, last one repeats
            status, body = value.pop(0) if len(value) > 1 else value[0]
            return httpx.Response(status, json=body) if not isinstance(body, str) else httpx.Response(status, text=body)
        if isinstance(value, tuple):
            status, body = value
            return httpx.Response(status, json=body) if not isinstance(body, str) else httpx.Response(status, text=body)
        return httpx.Response(200, json=value)

    @property
    def methods(self) -> set[str]:
        return {m for m, _ in self.calls}

    def client(self, base: str | None = BASE, retries: int = 2) -> Poc4Client:
        return Poc4Client(base, max_retries=retries, backoff=0.1, client=httpx.Client(transport=httpx.MockTransport(self._handle)), sleep=self.sleeps.append)
