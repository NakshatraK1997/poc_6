"""Allowed values for every enumeration (financial-model.md 9.3, database-design.md).
Each tuple is mirrored by a CHECK constraint in supabase/migrations; a test keeps them in step."""

SOURCE_TYPES = ("user", "import", "agent")
STATUSES = ("proposed", "accepted", "rejected")
CASE_MODES = ("independent", "integrated")
CASE_STATUSES = ("draft", "scoped", "modelled", "analysed", "in_review", "approved", "rejected", "archived")
INPUT_CATEGORIES = ("company", "process", "volume", "current_cost", "scope", "other")
COST_TYPES = ("one_time", "recurring")
COST_METHODS = ("fixed", "volume_x_unit")
COST_CATEGORIES = (
    "licence", "infrastructure", "development", "integration", "data_preparation", "training",
    "change_management", "support_maintenance", "llm_usage", "personnel", "contingency", "other",
)
FREQUENCIES = ("monthly", "quarterly", "annual")
BENEFIT_TYPES = ("time_saving", "cost_reduction", "error_reduction", "revenue_uplift", "risk_avoidance", "other")
CALC_METHODS = ("time_x_rate", "unit_saving", "fixed_monthly")
CONFIDENCES = ("low", "medium", "high")
EVIDENCE_TYPES = ("user_provided", "document_supported", "ai_inferred")
ASSUMPTION_CATEGORIES = ("scope", "volume", "cost", "benefit", "adoption", "technical", "organisational", "financial", "other")
LINKED_ENTITY_TYPES = ("cost_item", "benefit_item", "case_input", "scenario")
IMPACT_LEVELS = ("low", "medium", "high")
SCENARIO_KINDS = ("worst", "expected", "best", "custom")
ADJUSTMENT_TARGET_TYPES = ("global", "cost_item", "benefit_item", "cost_category", "benefit_type")
ADJUSTMENT_PARAMETERS = (
    "benefit_multiplier", "volume_multiplier", "realisation_multiplier", "cost_multiplier",
    "one_time_cost_multiplier", "recurring_cost_multiplier", "delay_months", "ramp_extra_months",
)
SOURCE_REF_TYPES = ("import_item", "case_input", "document", "user_note", "external", "reference")
RISK_CATEGORIES = ("delivery", "adoption", "technical", "data_quality", "compliance", "vendor", "financial", "other")
AGENTS = ("scoper", "cost_modeller", "benefit_modeller", "risk_sensitivity", "output_builder")
AGENT_RUN_STATUSES = ("queued", "running", "succeeded", "failed", "cancelled")
PIPELINE_STATUSES = ("queued", "running", "awaiting_review", "succeeded", "failed", "cancelled")
COST_LIBRARIES = ("dev_rate_card", "cloud_pricing", "llm_pricing", "support_maintenance")
BENEFIT_LIBRARIES = ("productivity_benchmark", "time_saving", "error_reduction", "revenue_improvement")
REFERENCE_LIBRARIES = COST_LIBRARIES + BENEFIT_LIBRARIES
VERIFICATION_STATUSES = ("unverified", "verified")
