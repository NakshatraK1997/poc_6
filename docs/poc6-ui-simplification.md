# POC 6 UI simplification: the five-stage workflow

A frontend and workflow change. The five agents, the Python `Decimal` financial engine, the database schema and migrations, the existing
formulas and the approval restrictions are unchanged. Two small backend additions support the new first two stages (below).

## Navigation
Sidebar: **Dashboard, Business Cases, Create Business Case, Reference, Settings.** A business case opens at `/cases/:id/:stage`, with a
horizontal stepper for the five stages. Later stages unlock as earlier ones are completed; completed stages can be reopened.

Removed from the sidebar (the capability lives on in a stage): Cost Modelling, Benefit Modelling, Assumptions, POC 4 Import, AI Analysis,
Proposal Review, Financial Analysis, Scenario Review, Reports, Review & sign-off, Libraries. Old URLs (`/pipeline`, `/review`, `/costs`, ...)
redirect to the stage that now holds the feature (for the case last opened). `/cases/:id/details` keeps edit, archive and delete.

| Stage | URL stage | Contains |
|---|---|---|
| 1 Upload / Enter use case | `input` | Document upload (primary), manual entry, POC 4 import (same read-only integration), uploaded-document status |
| 2 Extract & review | `review` | Editable problem / process / challenges / solution / improvements / metrics; missing fields flagged; explicit Confirm |
| 3 AI analysis | `analysis` | One "Run AI analysis" button (all five agents, Scoper checkpoint kept), progress, proposal accept / edit / reject for costs, benefits, assumptions, risks, scenarios; manual add/edit of items |
| 4 Financial analysis | `financials` | Key figures and Conservative / Expected / Optimistic comparison, all from the backend engine |
| 5 Business case report | `report` | Generate (DRAFT until approved), preview, Word, PowerPoint and Excel download, approve with a typed name (not verified), optional review and sign-off status |

## Backend additions
1. `POST /api/business-cases/{id}/documents` (multipart `file`; PDF, DOCX, TXT; 10 MB). Reads the text (pymupdf, python-docx), asks the LLM for
   six narrative fields and stores them as **proposed** `extract_<field>` inputs (`source_type=agent`, source reference of type `document`).
   The upload itself is one accepted `document_<n>` input (name, type, extraction status). No schema change; the raw text is not stored.
   Agents see only *accepted* inputs, so nothing from a document is used until the user confirms it in stage 2. If the LLM is unavailable
   the document is still recorded and the user types the fields. A new upload supersedes earlier extracted fields (rejected, kept for audit).
   New dependencies (approved): `pymupdf`, `python-docx`, `python-multipart`.
2. `scenarios[].run_rate` on the analysis response: monthly and annual operating cost and annual savings, summed in Python (`Decimal`) from the
   stored cash flow of the **last 12 months of the horizon**. The browser formats these strings and calculates nothing.

## Reference page (formerly Libraries)
Read-only for ordinary users. The token cost calculator and all value-editing controls are removed from the user interface. The backend
calculator (`/calculators/llm-usage`) and the libraries stay available to the agents. An administrator can switch on *Settings > Administrator >
Show reference-data editing tools* to get the add / edit / verify / import controls back (a local browser flag, not a security boundary:
the API itself is protected only by the shared key).

## Safeguards kept
AI proposes (all agent output is `proposed`), Python validates (engine and run-rate), humans decide (stage 2 confirm, stage 3 accept/reject).
There is no Finalise button. A draft report can be approved with a typed approver name (interim model, see `docs/approval-and-authorisation.md`); the name is shown as not verified, and approved reports lose the DRAFT label.

## Tests
Backend: `tests/agents/test_documents.py` (upload, extraction, supersede, failure modes, agent visibility, document-to-report end to end),
run-rate test in `tests/agents/test_analysis_api.py`. Frontend: `src/test/workflow.test.tsx` (stages, navigation, upload, review, run, dashboard,
report); legacy page tests now render the embedded page components directly (`src/test/helpers.tsx`).
