# Pricing and benchmark libraries (final stage)

Table `poc6.reference_data` (migration `0007_reference_data.sql`). **No rows are shipped**: the libraries are empty until a person enters values from a source they can cite. Nothing is hardcoded in code, prompts, tests (other than clearly fictional fixtures) or the UI.

| Library | Used by | Typical unit |
|---|---|---|
| `dev_rate_card` - internal development rate cards | Cost Modeller | per day / hour |
| `cloud_pricing` - cloud infrastructure pricing | Cost Modeller | per month / GB / hour |
| `llm_pricing` - provider/model token pricing (`attributes.token_direction` = `input` or `output`) | Cost Modeller | per 1,000,000 tokens |
| `support_maintenance` - support and maintenance costs | Cost Modeller | per month / % of build per year |
| `productivity_benchmark` - industry productivity | Benefit Modeller | fraction / minutes per unit |
| `time_saving` - time-saving estimates | Benefit Modeller | minutes per unit |
| `error_reduction` - error-reduction benchmarks | Benefit Modeller | fraction |
| `revenue_improvement` - revenue-improvement benchmarks | Benefit Modeller | fraction |

## Mandatory fields (database CHECKs and API validation)
`name`, `unit`, `value_low <= value_expected <= value_high` (the **estimation range**), `source_name`, `assumptions`, `confidence` (low/medium/high); `currency` for the four cost libraries. Optional: `source_reference`, `source_url`, `source_date`, `industry`, `region`, `description`, `attributes`.

## Verification
`verification_status` is `unverified` (default) or `verified`. Verifying needs an `X-Actor` name, stored as `verified_by` and labelled *not authenticated* (shared-key model, see `approval-and-authorisation.md`). Changing a value or source resets a verified row to `unverified`. Retire a row with `active=false` (rows are never deleted, so existing citations stay resolvable). It is a data-curation flag, not an approval.

## API
`GET /api/reference-data/libraries`, `GET|POST /api/reference-data`, `GET|PATCH /api/reference-data/{id}`, `POST /api/reference-data/{id}/verification {verified}`, `POST /api/reference-data/import {items[]}` (all-or-nothing, up to 200), `POST /api/calculators/llm-usage`.

## How agents use it
- The Cost and Benefit Modeller snapshots carry the active rows of their libraries (verified first, matching industry or industry-agnostic) as `reference_data` and as `source_catalog` entries of type `reference`.
- A proposal that uses a row cites it in `source_refs` as `{"type":"reference","id":...}`. The id must exist in the catalog (invented ids fail validation).
- **Required for every proposed cost or benefit:** confidence, rationale (assumptions), `evidence_type`, and an **estimation range** (`uncertainty_low_rate` / `uncertainty_high_rate`, multipliers of the expected value). `document_supported` / `user_provided` evidence needs a source ref; otherwise the value is `ai_inferred` (never high confidence).
- An unverified reference cannot support `high` confidence. An AI-inferred revenue upside cannot count towards ROI.
- With no library rows the snapshot contains `reference_data_notice`: every amount is an unconfirmed estimate and the missing reference is listed in `missing_information`.
- Agents never multiply tokens by prices. The deterministic calculator `POST /api/calculators/llm-usage` (Decimal: tokens / 1,000,000 x price) gives the cost per request for the user to enter as a `volume_x_unit` cost. It warns when 4 decimals would lose precision, and states that the result is an internal estimate, **not a client price commitment**.

Prompt versions: `cost-modeller-2`, `benefit-modeller-2` (Stage 3 schemas unchanged; additive rules).
