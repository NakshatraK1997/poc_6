"""The five agents. They know prompts, contracts and semantic checks - never the database, the engine or HTTP."""
from app.agents.base import Agent
from app.agents.benefit_modeller import BenefitModeller
from app.agents.cost_modeller import CostModeller
from app.agents.output_builder import OutputBuilder
from app.agents.risk_sensitivity import RiskSensitivity
from app.agents.scoper import Scoper

REGISTRY: dict[str, Agent] = {a.name: a for a in (Scoper(), CostModeller(), BenefitModeller(), RiskSensitivity(), OutputBuilder())}
PIPELINE_ORDER = ("scoper", "cost_modeller", "benefit_modeller", "risk_sensitivity", "output_builder")

__all__ = ["Agent", "REGISTRY", "PIPELINE_ORDER"]
