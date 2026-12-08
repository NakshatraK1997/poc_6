# AI-Powered Business Case Builder (POC 6) - Documentation

Build a business case (costs, benefits, ROI, payback, best/expected/worst scenarios) from manual input or from POC 4 (Process Reimagine Engine), using five AI agents and a deterministic financial engine.

**Status:** Stage 1 (requirements, architecture, database and API design) complete and awaiting review. Nothing is implemented.

| Document | One-line summary |
|---|---|
| [requirements.md](requirements.md) | Goals, repository findings, functional and non-functional requirements, open questions |
| [system-architecture.md](system-architecture.md) | Components, decisions, data flow, calculation flow, POC 4 integration, security |
| [database-design.md](database-design.md) | 20 tables, constraints, ER diagram, POC 4 field mapping |
| [api-design.md](api-design.md) | REST contracts: CRUD, validation, imports, agents, analysis, scenarios, approvals, reports, history |
| [agent-design.md](agent-design.md) | Scoper, Cost Modeller, Benefit Modeller, Risk & Sensitivity Analyst, Output Builder, orchestration |
| [financial-model.md](financial-model.md) | Formulas, scenarios, sensitivity, edge cases, worked examples |
| [workflows.md](workflows.md) | Independent and Integrated Mode, pipeline, approval, report, history, error paths |

## Design principles
- **AI proposes, Python validates, humans decide.** Agents output parameters, never totals.
- **Deterministic engine** (`Decimal`, no LLM) for every number.
- **One data model for both modes**; imports are editable, validated, source-traced snapshots.
- **Extensible by adapters** for future POC integrations.
