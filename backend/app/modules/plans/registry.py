from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field


class Plan(BaseModel):
    id: Literal["basic", "plus"]
    name: str
    available: bool
    analyses: int = Field(gt=0)
    cycle: Literal["week", "month"]
    maxBytes: int = Field(gt=0)
    retentionDays: int = Field(ge=0)
    pricing: Literal["free", "pending"]
    additionalCredits: bool
    commercialRulesPending: list[str]


class PlanRegistry(BaseModel):
    version: str
    plans: list[Plan]


@lru_cache
def get_plans() -> PlanRegistry:
    return PlanRegistry.model_validate_json(Path(__file__).with_name("plans.v1.json").read_bytes())
