"""Pydantic models: the shape of the structured output (JobAnalysis)."""

from typing import Literal

from pydantic import BaseModel, Field


class Role(BaseModel):
    title: str
    seniority: Literal["intern", "junior", "mid", "senior", "lead"] | None
    company: str | None
    summary: str


class Skill(BaseModel):
    name: str
    category: Literal["technical", "tool", "soft"]
    priority: Literal["must-have", "nice-to-have"]
    evidence: str


class Topic(BaseModel):
    name: str
    difficulty: Literal["easy", "medium", "hard"]
    why: str
    example_questions: list[str]


class Task(BaseModel):
    task: str
    frequency: Literal["daily", "weekly", "monthly"]


class JobAnalysis(BaseModel):
    role: Role
    skills: list[Skill]
    topics: list[Topic]
    tasks: list[Task]


class JobAnalysisCoT(BaseModel):
    """JobAnalysis + `reasoning` for CoT prompts. The field comes first, so the model thinks before it answers."""

    reasoning: str = Field(description="Your step-by-step notes, following the CHAIN OF THOUGHT steps. Short notes, not prose.")
    role: Role
    skills: list[Skill]
    topics: list[Topic]
    tasks: list[Task]


class JobAnalysisGuarded(BaseModel):
    """JobAnalysisCoT + `refusal` for the defensive prompt (v6). Off-topic input -> refusal set, everything else empty."""

    refusal: str | None = Field(
        description="null for a real job description. Otherwise one short, polite English sentence "
        "that says what this app does and asks for a job description."
    )
    reasoning: str = Field(description="Your step-by-step notes, following the CHAIN OF THOUGHT steps. Short notes, not prose.")
    role: Role | None
    skills: list[Skill]
    topics: list[Topic]
    tasks: list[Task]
