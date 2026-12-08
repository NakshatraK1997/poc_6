# Requirements - POC 6 AI-Powered Business Case Builder

Status: **Stage 1 design, awaiting review.** Nothing in this document is implemented.

## 1. Purpose
Turn an AI use case into a defensible business case: costs, benefits, ROI, payback and best / expected / worst scenarios, with a report a decision maker can approve. AI agents propose inputs and narrative; **a deterministic backend engine does all arithmetic**; a human reviews and approves.

## 2. Repository findings that shape the requirements
| Finding | Consequence |
|---|---|
| `D:\poc_6` is empty (no code, no docs, no config). | There is no POC 6 stack to preserve. |
| `D:\POC_4` (Process Reimagine Engine) is the only related codebase: FastAPI + Pydantic, Supabase Postgres, React 19 + Vite + Tailwind + React Flow, Groq/Gemini/custom LLM wrapper, pytest. | POC 6 adopts the same stack and conventions (section 9), so the two POCs can share patterns and, later, code. |
| POC 4 has **no authentication**; the backend uses a Supabase service-role key and RLS blocks the anon key; anyone who can reach its API can use it. | POC 6 must not copy the open API. Initial POC: shared API key + network restriction + unverified actor; real users in phase 2 (AD-10, OQ-1). |
| POC 4 stores each stage as JSONB columns on `analyses`; AI output is validated with Pydantic with one retry; recommendations are human-accepted before use; "no invented facts". | POC 6 reuses the validate-and-retry and human-in-the-loop principles, but uses relational tables for financial data (needs constraints and auditing). |
| POC 4 simulation output: scenarios `conservative / expected / optimistic` with `time_reduction_pct`, `effort_reduction_pct` (0-100), optional `monthly_volume`, `time_minutes_per_case`, `effort_minutes_per_case`, `labour_cost_per_hour`, and savings per case/month. Opportunities have **qualitative** `expected_benefit`. Step durations are free text. | Integrated Mode import mapping is defined in `workflows.md` and `database-design.md`. POC 4 gives no implementation costs, so these must always be entered or modelled in POC 6. |
| POC 4 docs: Markdown in `docs/`, a `docs/README.md` index, sections "Goal / What was built / API", ASCII architecture. | These documents follow that layout; `docs/README.md` is added as an index. |

## 3. Users
| Role | Needs |
|---|---|
| Business Analyst (author) | Create and edit cases, run agents, review proposals, generate reports. |
| Finance Reviewer | Challenge assumptions, see formulas and scenarios, approve or reject. |
| Executive Sponsor (reader) | Read the report, see headline ROI / payback and the risk range. |
| Admin / Operator | Configure LLM providers, defaults, monitor failed runs. |

Roles are logical; role enforcement depends on OQ-1.

## 4. Operating modes
| | Independent Mode | Integrated Mode |
|---|---|---|
| Data source | User enters everything. | Process data, bottlenecks, automation opportunities and savings imported from POC 4, then edited. |
| Data model, engine, agents, reports | **Identical** | **Identical** |
| Extra | - | Import records with source traceability, validation and refresh/diff. |

A case has a `mode` (`independent` or `integrated`). An independent case can later attach an import (it then becomes `integrated`); the data model needs no change. Mode only changes where input rows come from (`source_type`).

## 5. Functional requirements
Priority: **M** must, **S** should, **C** could.

### 5.1 Business cases
| ID | Requirement | P |
|---|---|---|
| FR-1 | Create, read, update, list, archive and delete business cases. | M |
| FR-2 | A case has a currency, a horizon in months (default 36, range 12-60), optional discount rate, and a status (`draft`, `scoped`, `modelled`, `analysed`, `in_review`, `approved`, `rejected`, `archived`). | M |
| FR-3 | Concurrent edits are detected (optimistic `revision`); stale writes are rejected. | M |
| FR-4 | Clone a case or a historical version into a new case. | S |

### 5.2 Inputs (both modes)
| ID | Requirement | P |
|---|---|---|
| FR-5 | Capture company details, AI use case description, process volumes, current costs, expected benefits, implementation costs and assumptions. Costs may be **fixed** (amount) or **variable** (volume x unit cost, recurring or one-time). | M |
| FR-6 | Every input, cost, benefit and assumption records its **origin** (`user`, `import`, `agent`) and whether the user has edited it. | M |
| FR-7 | Validation reports issues with severity (`error` blocks analysis, `warning` does not), a stable code and the offending field. Analysis scope rule: nothing accepted = error; cost-only or benefit-only = analysable with warning but not approvable; combined = full (`financial-model.md` 9.1). | M |
| FR-8 | Agent-proposed and import-derived items start as `proposed` and become part of the model only when accepted by a user. Both carry the same provenance fields (`import_item_id`, `agent_run_id`, `source_refs`). | M |

### 5.3 Integrated Mode (POC 4 import)
| ID | Requirement | P |
|---|---|---|
| FR-9 | Browse POC 4 documents/analyses and preview what would be imported. | M |
| FR-10 | Import process steps, bottlenecks, **accepted** automation opportunities and simulation estimates as a **snapshot** (later POC 4 changes do not silently alter the case). | M |
| FR-11 | Each imported value keeps its source (system, analysis id, entity id, path), the original value and the current value; edits are flagged, not overwritten. | M |
| FR-12 | Imported data is validated (types, ranges, units, completeness) before it can be applied; AI-estimated POC 4 values are labelled `ai_estimate` and need user confirmation. | M |
| FR-13 | Detect that a POC 4 analysis changed or is marked stale, and offer a refresh with a diff. | S |
| FR-14 | Import through a **source adapter** interface so further POCs can be added without model changes; a JSON-file import path exists for offline use. | M |

### 5.4 Agents
| ID | Requirement | P |
|---|---|---|
| FR-15 | Five agents: Scoper, Cost Modeller, Benefit Modeller, Risk & Sensitivity Analyst, Output Builder (see `agent-design.md`). | M |
| FR-16 | Agents run individually or as a pipeline; runs are asynchronous, persisted, observable and repeatable. | M |
| FR-17 | Agent output is schema-validated with one retry; invalid output twice fails the run without changing the case. | M |
| FR-18 | Agents never output computed totals, ROI or payback. They output parameters (quantities, unit rates, ranges), rationale, evidence type and confidence. | M |
| FR-19 | Every agent run stores its input snapshot, output, provider, model, attempts, timings and error. | M |

### 5.5 Financial analysis
| ID | Requirement | P |
|---|---|---|
| FR-20 | Compute initial investment, recurring costs, monthly and annual benefits, net benefit, ROI, payback period and cumulative cash flow, per scenario (formulas in `financial-model.md`). | M |
| FR-21 | Best, expected and worst scenarios, defined as adjustments to the expected model, editable by the user. | M |
| FR-22 | One-at-a-time sensitivity (tornado) over selected drivers. | M |
| FR-23 | Optional NPV when a discount rate is set. | S |
| FR-24 | Results are reproducible: same inputs + engine version -> same outputs. Each result stores the case revision, input hash and engine version and is flagged **stale** when inputs change. | M |
| FR-25 | A stateless "preview" calculation lets the UI show what-if changes without saving. | S |

### 5.6 Reports, approvals, history
| ID | Requirement | P |
|---|---|---|
| FR-26 | Generate (asynchronously, with a pollable status: `queued`, `generating`, `draft`, `final`, `superseded`, `failed`) a business case report (executive summary, scope, assumptions, costs, benefits, scenarios, risks, sensitivity, recommendation) as JSON, Markdown and Word (.docx), matching POC 4 export formats. | M |
| FR-27 | All numbers in a report come from stored engine results; narrative from the Output Builder is checked against them (no number in prose that is not in the results). | M |
| FR-28 | Approval workflow: submit for review, approve or reject with comment; any later edit invalidates the approval and returns the case to `draft`/`modelled`. | M |
| FR-29 | History: audit log of changes, immutable version snapshots at key points, version diff. | M |
| FR-30 | PDF export. | C |

## 6. Non-functional requirements
| ID | Requirement |
|---|---|
| NFR-1 | **Determinism:** engine uses `Decimal`, no floats, no LLM calls, no randomness, no wall-clock dependence. |
| NFR-2 | **Accuracy:** money stored `numeric(18,2)`, rates as fractions `numeric(9,6)`; rounding only at presentation (half-even, 2 dp money, 1 dp percentages) - see `financial-model.md`. |
| NFR-3 | **Security:** API protected by a shared key and a trusted network in the initial POC (no user login; `actor` unverified); LLM keys, API key and Supabase service-role key stay in the backend; RLS enabled on all tables with no anon/authenticated access; no secrets in logs, prompts or reports; user text is untrusted when put in prompts (`system-architecture.md` section 9). |
| NFR-4 | **Provider independence:** LLM access via a wrapper with primary and fallback providers (POC 4 pattern). |
| NFR-5 | **Performance:** engine analysis of a case (3 scenarios, 60 months, up to 200 line items) completes in under 1 second; agent pipeline runs in background. |
| NFR-6 | **Reliability:** an agent failure never corrupts the case; partial pipeline results are kept; in-flight runs interrupted by a restart are marked `failed` on startup. |
| NFR-7 | **Traceability:** every number in the model can be traced to a user entry, an import item or an agent run. |
| NFR-8 | **Testability:** the engine and validators are pure and unit-testable; agents are tested with mocked LLM responses (POC 4 approach). |
| NFR-9 | **Minimal dependencies:** no new runtime dependency is required beyond POC 4's list (`Decimal` is standard library). |
| NFR-10 | **Input limits:** every numeric, text and count input has a documented range enforced at the API, validation service and database (`financial-model.md` 9.3). |

## 7. Out of scope (Stage 1 and the first release)
- Any implementation in Stage 1 (frontend, API, agents, migrations, engine).
- Multi-currency conversion within one case; tax, depreciation, inflation indexes (escalation per item only); Monte Carlo simulation.
- Real-time collaborative editing; notifications; SSO (pending OQ-1).
- Editing POC 4 data from POC 6 (the import is read-only towards POC 4).

## 8. Acceptance criteria for Stage 1
- Seven design documents exist in `docs/`, cross-consistent (same table, field, route and agent names).
- Every requirement above is covered by at least one workflow, table, API or agent in the other documents.
- Open questions are listed and none is silently guessed (marked `[NEED]`).
- No application code, migration or dependency was added.

## 9. Technology baseline (assumption, pending approval - OQ-2)
Because POC 6 has no existing stack, the baseline copies POC 4: Python + FastAPI + Pydantic v2 + `pydantic-settings`, Supabase (Postgres, service-role key from the backend), React + Vite + TypeScript + Tailwind, `httpx` for HTTP, `python-docx` for Word, pytest. Backend folders: `routers/`, `agents/`, `services/`, `models/`, plus a new `finance/` package for the engine (POC 4 uses `simulation/` for the same purpose).

## 10. Open questions
| ID | Question | Why it matters |
|---|---|---|
| OQ-1 | **Authentication and roles:** proposed for the initial POC: no login, shared `X-API-Key`, trusted network, unverified `actor`; Supabase Auth in phase 2. Approve this, or require login now? | Approvals, audit actor, role checks. Design stores an `actor` text field so either answer works. `[NEED: decision from product owner]` |
| OQ-2 | Confirm POC 6 uses the POC 4 stack and LLM wrapper (copy, shared package, or git submodule?). | Avoids divergence. `[NEED: decision]` |
| OQ-3 | Same Supabase project as POC 4 or a separate one? | Affects whether direct DB reads are even possible (design uses HTTP, so it is not required). |
| OQ-4 | Where is POC 4's API deployed (base URL, any auth) in the environments POC 6 will run in? | Needed by the POC 4 adapter. `[NEED: URL and access method from POC 4 owners]` |
| OQ-5 | Default scenario factors (best / worst) and default horizon, discount rate, benefit capture rate. | Finance policy; design ships configurable defaults (`financial-model.md` section 9) that need sign-off. `[NEED: finance owner]` |
| OQ-6 | Are "capacity" (time freed, not cashed) benefits counted in ROI? | Design counts only benefits flagged `include_in_roi`; default for time savings is a capture rate below 100%. `[NEED: finance owner]` |
| OQ-7 | Report branding/template and PDF need. | FR-30 priority. |
| OQ-8 | Does POC 4 plan to expose a stable "export for POC 6" endpoint? | The adapter currently composes three existing GET endpoints; a stable export would be simpler. |
