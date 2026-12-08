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

## What is deliberately NOT available: approval and sign-off
The API is protected by **one shared key** and `X-Actor` is **free text**. Neither identifies a person, so nobody can be *authorised* to:
- validate baseline figures as client finance,
- sign off a business case before client delivery.

Therefore:
- `POST /api/business-cases/{id}/approvals` always answers `403 approval_authority_unavailable` (whatever actor is claimed).
- There is no endpoint, flag or database path that sets a case to `approved`; `PATCH` accepts only `archived`.
- `GET /api/approvals/authority` states this, and `GET /api/business-cases/{id}/review-status` returns a read-only checklist (scope, items, baseline validation, analysis, scenarios/risks, report, sign-off). Baseline validation and sign-off are reported as `blocked`.
- Every PPTX/XLSX is marked **DRAFT - not approved for client delivery**. `can_deliver_to_client` is always `false`.
- The unused `approvals` table (migration 0005) is untouched.

## What must exist before approval can be enabled (decision OQ-1, product owner)
1. Individual authentication (Supabase Auth or company SSO): every request carries a verified user id.
2. A role model: consultant, client finance reviewer, sign-off approver; separation of duties (the author cannot sign off).
3. An approvals API that checks the verified role server-side and writes `approvals` (requested -> approved/rejected, invalidated by any later edit - already designed in `docs/workflows.md`).
4. Authorisation tests: a shared-key caller, an unverified `X-Actor`, a wrong role and the author are all refused.

Until then, client finance validation and final sign-off must happen outside the tool, and exports must not be sent to a client.
