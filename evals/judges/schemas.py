"""Pydantic models for the judge output (EDD step 4).

One verdict per criterion S1-S5 (see EVAL_SPEC.md section 4 + 6).
Field order matters: the model writes the fields top to bottom, so `reason`
comes FIRST. The judge thinks it through before it decides (chain of thought).

Pass rule (decided 2026-12-09): pass = no clear error. One clear error = fail.
Borderline items don't count as a fail.
"""

from typing import Literal

from pydantic import BaseModel, Field


class CriterionVerdict(BaseModel):
    reason: str = Field(description="Short reasoning, written before the verdict.")
    failed_items: list[str] = Field(description="The items that clearly fail this criterion. Empty if none.")
    verdict: Literal["pass", "fail"]


class JudgeResult(BaseModel):
    s1_skill_coverage: CriterionVerdict
    s2_evidence_supports_skill: CriterionVerdict
    s3_priority: CriterionVerdict
    s4_category: CriterionVerdict
    s5_placement: CriterionVerdict
