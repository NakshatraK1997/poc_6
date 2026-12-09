# Human review, approval and authorisation (final stage)

## What is enforced today
| Rule | Enforcement |
|---|---|
| AI never accepts its own proposals | Agent output is stored as `proposed`. `auto_accept` is refused with `403 auto_accept_disabled` unless the operator sets `ALLOW_DEMO_AUTO_ACCEPT=true` (demos/tests only; off by default). Proposed and rejected rows never reach the engine. |
| Consultants review proposals | Accept / reject / edit per row (`POST .../cost-items|benefit-items|assumptions|risks|scenarios/review`, `PATCH`). The accepting name (`X-Actor`) is stored and labelled **unverified**. |
| Financial results are never written by AI | Engine results are written only by `POST /business-cases/{id}/analysis`; agents output parameters only. |
| Reports and exports use stored results | Every figure carries a `ref`; PPTX/XLSX are built from the stored report and analysis. |
| Locked cases | A case in `in_review` or `approved` cannot be edited (existing `case_locked` rule). |
| Finalising a report | `POST /reports/{id}/finalize` needs a case in status `approved`. |

## Interim sign-off: a typed approver name (decision OQ-1, interim model)
The API is protected by **one shared key** and there is no individual login. The product owner chose the interim model: a person signs off a report by **typing their name**. This is a record, not an authorisation:
- `POST /api/business-cases/{id}/approvals` takes `{report_id, approver_name, comment?}`. It needs a **draft** report that is current (same case revision and analysis) and no pending AI proposals; otherwise `409 report_not_draft | stale_report | stale_analysis | proposals_pending`. A blank name is `422`.
- On success it writes an `approvals` row (`status approved`, `decided_by` = the typed name) and sets the report to `final`. The case is **not** locked and its status is not changed.
- The name is always labelled **not verified**: `identity_verified: false` and the note "Approver name entered by the user; not verified by login." appear in the API, in the review page and in every export.
- Approved reports show **APPROVED by <name> on <date>** in the PPTX, XLSX and DOCX in place of the DRAFT label. Unapproved reports keep the DRAFT label.
- `GET /api/business-cases/{id}/review-status` returns the `approval` and `can_deliver_to_client` (true only when the latest final report has an approval). The baseline "client finance validation" row is informational: it is not recorded in this tool.
- Anyone who can use the API key can approve. Do not treat an approved report as independently authorised.

## What *verified* approval would need
1. Individual authentication (Supabase Auth or company SSO): every request carries a verified user id.
2. A role model: consultant, client finance reviewer, sign-off approver; separation of duties (the author cannot sign off).
3. An approvals API that checks the verified role server-side and writes `approvals` (requested -> approved/rejected, invalidated by any later edit - already designed in `docs/workflows.md`).
4. Authorisation tests: a shared-key caller, an unverified `X-Actor`, a wrong role and the author are all refused.

Until then, client finance validation happens outside the tool, and an approval is only as trustworthy as the person who typed the name.
