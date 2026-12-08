"""Pydantic models: the shape of the structured output (JobAnalysis)."""

from typing import Literal

from pydantic import BaseModel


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
