import streamlit as st
import os
import dotenv
from openai import OpenAI
from typing import Literal  # CHANGED: needed for fixed values in the models below
from pydantic import BaseModel

_ = dotenv.load_dotenv(dotenv.find_dotenv())

client = OpenAI(
    api_key = os.environ.get('OPENROUTER_API_KEY'),
    base_url = "https://openrouter.ai/api/v1"
)


def get_completion(prompt, model="openai/gpt-6-luna"):
    messages = [{"role": "user", "content": prompt}]
    response = client.chat.completions.create(
        model=model,
        messages=messages,
        temperature=0, # this is the degree of randomness of the model's output
    )
    return response.choices[0].message.content


# =======

# Pydantic models = the "shape" of the JSON the LLM has to return (Stage 1)
# CHANGED: class names now in PascalCase and singular (one object = one Skill);
#          the plural lives in the field name, e.g. skills: list[Skill]

class Role(BaseModel):                     # CHANGED: ROLE -> Role
    title: str
    # CHANGED: list["senior", "junior"] -> Literal[...]
    #   list[X] means "a list of type X", so Pydantic searched for a class named "senior".
    #   Literal[...] means "exactly one of these values". Added intern/mid/lead as well.
    seniority: Literal["intern", "junior", "mid", "senior", "lead"] | None
    company: str | None
    summary: str

class Skill(BaseModel):                    # CHANGED: SKILLS -> Skill
    name: str
    # CHANGED: typo "catrgory" -> "category"; str -> Literal (fixed values from the mockup)
    category: Literal["technical", "tool", "soft"]
    # CHANGED: str -> Literal (fixed values from the mockup)
    priority: Literal["must-have", "nice-to-have"]
    evidence: str                          # quote from the JD (helps spot hallucinations)

class Topic(BaseModel):                    # CHANGED: TOPICS -> Topic
    name: str
    difficulty: Literal["easy", "medium", "hard"]  # CHANGED: list[...] -> Literal[...]
    why: str
    example_questions: list[str]

class Task(BaseModel):                     # CHANGED: TASKS -> Task
    task: str
    frequency: Literal["daily", "weekly", "monthly"]  # CHANGED: list[...] -> Literal[...]

class JobAnalysis(BaseModel):              # CHANGED: JD_OUTPUT_STRUCTURE -> JobAnalysis
    role: Role                             # one JD = one role, so no list
    skills: list[Skill]
    topics: list[Topic]                    # CHANGED: Topic -> list[Topic] (a JD has many topics)
    tasks: list[Task]                      # CHANGED: Task -> list[Task] (a JD has many tasks)
