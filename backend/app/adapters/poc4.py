"""Read-only HTTP adapter for POC 4 (Process Reimagine Engine). requirements.md FR-9..FR-14, api-design.md section 5.

Contract (verified against D:\\POC_4/backend/app/routers, not assumed):
    GET /api/documents                      -> [DocumentSummary]
    GET /api/documents/{doc_id}/analysis    -> AnalysisOut   (404 when the document has no analysis)
    GET /api/analyses/{analysis_id}         -> AnalysisOut   {id, document_id, process{title, summary, steps[]}, created_at}
    GET /api/analyses/{analysis_id}/stage3  -> Stage3Out     {bottlenecks{findings[]}, opportunities{opportunities[]}}  (404 until run)
    GET /api/analyses/{analysis_id}/stage4  -> Stage4Out     {simulation{...}, stale}                                    (404 until run)

Only GET is ever issued, so POC 4 data cannot be modified from here. POC 4 has no authentication, so no credential is sent.
Failures are translated to the API's error shape: unreachable -> 503 source_unavailable, unknown id -> 404, unexpected
response shape -> 502 source_contract_mismatch. Connection errors, timeouts and 5xx answers are retried with a short back-off.
"""
from __future__ import annotations

import logging
import re
import time
from collections.abc import Callable
from typing import Any

import httpx
from pydantic import BaseModel, ConfigDict, ValidationError

from app.errors import ApiError, not_found

log = logging.getLogger("poc6.poc4")
MAX_DOCUMENTS = 100
_SAFE_ID = re.compile(r"^[A-Za-z0-9_-]{1,100}$")  # ids go into URL paths: no slashes, dots or percent-escapes can reach another POC 4 route


def source_unavailable(message: str) -> ApiError:
    return ApiError(503, "source_unavailable", message)


def contract_mismatch(message: str) -> ApiError:
    return ApiError(502, "source_contract_mismatch", message)


class _Lenient(BaseModel):
    model_config = ConfigDict(extra="ignore")


class P4Step(_Lenient):
    id: str
    name: str
    type: str | None = None
    description: str | None = None
    role: str | None = None
    duration: str | None = None


class P4Process(_Lenient):
    title: str
    summary: str | None = None
    steps: list[P4Step]


class P4Analysis(_Lenient):
    id: str
    document_id: str | None = None
    process: P4Process
    created_at: str | None = None


class P4Finding(_Lenient):
    id: str
    step_ids: list[str] = []
    category: str | None = None
    title: str
    description: str
    reasoning: str | None = None
    impact: str | None = None
    severity: str | None = None
    confidence: str | None = None
    evidence_type: str | None = None
    evidence: str | None = None


class P4Opportunity(_Lenient):
    id: str
    step_ids: list[str] = []
    finding_ids: list[str] = []
    type: str | None = None
    title: str
    description: str
    reasoning: str | None = None
    expected_benefit: str | None = None  # qualitative text in POC 4: never a number
    risks: list[str] = []
    status: str = "pending"
    edited: bool = False


class P4Stage3(_Lenient):
    findings: list[P4Finding] = []
    opportunities: list[P4Opportunity] = []


class P4Savings(_Lenient):
    monthly_cost_saved: float | None = None
    monthly_time_saved_hours: float | None = None


class P4Scenario(_Lenient):
    scenario: str
    summary: str | None = None
    time_reduction_pct: float | None = None  # range is checked by the mapper so one bad value is one bad item, not a failed import
    effort_reduction_pct: float | None = None
    reasoning: str | None = None
    assumptions: list[str] = []
    confidence: str | None = None
    savings: P4Savings | None = None


class P4SimInputs(_Lenient):
    monthly_volume: float | None = None
    time_minutes_per_case: float | None = None
    effort_minutes_per_case: float | None = None
    labour_cost_per_hour: float | None = None


class P4Simulation(_Lenient):
    scenarios: list[P4Scenario] = []
    inputs: P4SimInputs = P4SimInputs()
    opportunities_fingerprint: str | None = None
    is_estimate: bool = True


class P4Snapshot(BaseModel):
    """What one import reads from POC 4. `raw` is the unmodified JSON per endpoint (stored as the import snapshot)."""
    analysis: P4Analysis
    findings: list[P4Finding] | None  # None = Stage 3 not run in POC 4
    opportunities: list[P4Opportunity] | None
    simulation: P4Simulation | None  # None = Stage 4 not run
    stale: bool
    source_version: str | None
    raw: dict[str, Any]


class Poc4Client:
    def __init__(self, base_url: str | None, *, timeout: float = 15, max_retries: int = 2, backoff: float = 0.5,
                 client: httpx.Client | None = None, sleep: Callable[[float], None] = time.sleep) -> None:
        self._base = (base_url or "").rstrip("/")
        self._max_retries, self._backoff, self._sleep = max_retries, backoff, sleep
        self._client = client or httpx.Client(timeout=timeout)

    @property
    def configured(self) -> bool:
        return bool(self._base)

    # ------------------------------------------------------------------ transport
    def _get(self, path: str, *, missing_ok: bool = False) -> Any:
        """GET with retries. Returns parsed JSON, or None for a 404 when missing_ok."""
        if not self.configured:
            raise source_unavailable("POC 4 is not configured (POC4_BASE_URL is not set)")
        url = f"{self._base}{path}"
        last = "no response"
        for attempt in range(self._max_retries + 1):
            if attempt:
                self._sleep(self._backoff * (2 ** (attempt - 1)))
            try:
                res = self._client.get(url, headers={"Accept": "application/json"})
            except httpx.TimeoutException:
                last = "request timed out"
                continue
            except httpx.TransportError as exc:
                last = f"connection failed ({type(exc).__name__})"
                continue
            if res.status_code >= 500:
                last = f"POC 4 answered HTTP {res.status_code}"
                continue
            if res.status_code == 404:
                if missing_ok:
                    return None
                raise not_found("POC 4 resource")
            if res.status_code >= 400:
                raise contract_mismatch(f"POC 4 answered HTTP {res.status_code} for {path}")
            try:
                return res.json()
            except ValueError:
                raise contract_mismatch(f"POC 4 returned a body that is not JSON for {path}") from None
        log.warning("POC 4 unavailable for %s: %s", path, last)
        raise source_unavailable(f"POC 4 is unavailable: {last}")

    @staticmethod
    def _parse(model: type[BaseModel], data: Any, what: str):
        try:
            return model.model_validate(data)
        except ValidationError as exc:
            first = exc.errors(include_url=False, include_input=False)[0]
            where = ".".join(str(p) for p in first["loc"])
            raise contract_mismatch(f"POC 4 {what} has an unexpected shape at '{where}': {first['msg']}") from None

    # ------------------------------------------------------------------ reads
    def ping(self) -> bool:
        """True when POC 4 answers. Never raises: used for the integrations status list."""
        try:
            self._get("/api/documents")
            return True
        except ApiError:
            return False

    def list_documents(self) -> list[dict[str, Any]]:
        docs = self._get("/api/documents")
        if not isinstance(docs, list):
            raise contract_mismatch("POC 4 /api/documents did not return a list")
        out = []
        for d in docs[:MAX_DOCUMENTS]:
            if not isinstance(d, dict) or "id" not in d or "filename" not in d or not _SAFE_ID.fullmatch(str(d["id"])):
                raise contract_mismatch("POC 4 /api/documents returned an entry without a usable id and filename")
            analysis = self._get(f"/api/documents/{d['id']}/analysis", missing_ok=True)
            analysis_id = analysis.get("id") if isinstance(analysis, dict) else None
            out.append({"document_id": str(d["id"]), "filename": d["filename"], "status": d.get("status"), "created_at": d.get("created_at"),
                        "analysis_id": None if analysis_id is None else str(analysis_id)})
        return out

    def fetch(self, analysis_id: str) -> P4Snapshot:
        if not _SAFE_ID.fullmatch(analysis_id or ""):
            raise ApiError(422, "value.invalid", "analysis_id may only contain letters, digits, '-' and '_'", [
                {"severity": "error", "code": "value.invalid", "path": "analysis_id", "message": "analysis_id may only contain letters, digits, '-' and '_'"}])
        raw_analysis = self._get(f"/api/analyses/{analysis_id}")
        analysis = self._parse(P4Analysis, raw_analysis, "analysis")
        raw3 = self._get(f"/api/analyses/{analysis_id}/stage3", missing_ok=True)
        raw4 = self._get(f"/api/analyses/{analysis_id}/stage4", missing_ok=True)
        findings = opps = None
        if raw3 is not None:
            if not isinstance(raw3, dict):
                raise contract_mismatch("POC 4 stage3 did not return an object")
            b, o = raw3.get("bottlenecks"), raw3.get("opportunities")
            if b is not None or o is not None:
                s3 = self._parse(P4Stage3, {"findings": (b or {}).get("findings", []), "opportunities": (o or {}).get("opportunities", [])}, "stage3")
                findings = s3.findings if b is not None else None
                opps = s3.opportunities if o is not None else None
        sim, stale, version = None, False, None
        if raw4 is not None:
            if not isinstance(raw4, dict):
                raise contract_mismatch("POC 4 stage4 did not return an object")
            stale = bool(raw4.get("stale", False))
            if raw4.get("simulation"):
                sim = self._parse(P4Simulation, raw4["simulation"], "simulation")
                version = sim.opportunities_fingerprint
        return P4Snapshot(analysis=analysis, findings=findings, opportunities=opps, simulation=sim, stale=stale,
                          source_version=version or (raw4 or {}).get("updated_at") or (raw3 or {}).get("updated_at"),
                          raw={"analysis": raw_analysis, "stage3": raw3, "stage4": raw4})
