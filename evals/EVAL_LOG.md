# Eval Log

# Iteration 1 (2026-12-09)
First full loop with 2 cases before scaling up to 8.

## Setup
- Model: google/gemma-4-e2b (LM Studio, local), temp 0.2
- Prompts: v1 zero-shot (baseline, stays unchanged), v2 zero-shot structured
- Cases: tech-gitlab-01 (run fd14b975), design-duolingo-01 (run a7bc2a7a)

## Observations
### Promptv2-zeroshot | gemma-4 | Temp 0.2

#### fd14b975
- "Vue.js or Ract" is a "Tool" Skill category
- missing "safe, incremental delivery"
- "incident response" is a task 
- missing "communication" as soft-skill
- "Write maintainable, well-tested code and follow engineering practices for rollout safety and monitoring"
    is a skill, not a task
- "Safe & Incremental Delivery (DevOps)" is a skill, not a topic
    --> listed in "What you bring" in JD


#### a7bc2a7a
- "Mentor and lead" should be a topic


### Define success
- can well define between skills, topics, tasks
- can set correct skill category
- prioritize from position in JD (mentioned first -> more important)

## Results (code checks)
First run:

| prompt | D1 | D2 | D3 | D4 | D5 | D6 |
|---|---|---|---|---|---|---|
| v1 zero-shot | 2/2 | 0/2 | 2/2 | 2/2 | 2/2 | 2/2 |
| v2 zero-shot (structured) | 2/2 | 2/2 | 2/2 | 2/2 | 2/2 | 2/2 |

After making D2, D4 and D6 stricter (same outputs, only the checks changed):

| prompt | D1 | D2 | D3 | D4 | D5 | D6 |
|---|---|---|---|---|---|---|
| v1 zero-shot | 2/2 | 0/2 | 2/2 | 2/2 | 2/2 | 2/2 |
| v2 zero-shot (structured) | 2/2 | 2/2 | 2/2 | 1/2 | 2/2 | 2/2 |

All green doesn't mean all good. Before the changes D4 and D6 were passing things they shouldn't.

## Findings
- **D5 Duolingo (input)**: label was senior/lead but "Senior" wasn't anywhere in the JD text
    --> added the job title to jd_text, passes now
- **D2 Duolingo, v1 (prompt)**: 6/6 quotes not found. Every evidence is 2-3 real quotes joined with ";".
    Schema only allows one string (`evidence: str`) and v1 says nothing about quotes, so Gemma squeezes them together.
    --> I only want one quote anyway. Next prompt version gets "exactly one verbatim quote, never joined". v1 stays as baseline.
- **D2 GitLab, v1 (output)**: 2/5 not verbatim. "and" became "with", and "Vue.js. (preferred) or React." became "Vue.js or React (preferred)".
    --> not a hallucination, but also not a quote. Not acceptable, check stays strict.
- **D2 tolerance (check)**: spec allowed 1 miss per run. If every skill needs a real quote that makes no sense
    --> 0 misses. If a real quote fails because of formatting, fix normalise(), not the threshold.
- **v2 vs v1 on D2**: v2 asks for "a short VERBATIM quote from the JD", v1 doesn't mention evidence at all. That's why v2 passes.
    Only 2 cases though, so it's a hint, not proof.
- **D4 too loose (check)**: substring match in both directions, so "Designer" passes for "Senior Product Designer"
    --> exact match
- **D6 too loose (check)**: only checks skills, topics and questions, not tasks. tasks=[] passes
    --> needs at least 1 task
- **D4 Duolingo, v2 (prompt)**: title is "Senior Product Designer — Duolingo". Found by the new strict D4.
    --> not acceptable, the title should only be the role. Fix in the prompt, not in the label.

## Changes
- D2: 0 misses per run (was max 1)
- D4: exact match after clean_title (was substring). Label can be a list of accepted titles, like seniority.
- D6: added at least 1 task
- updated in EVAL_SPEC.md (section 4 and 10) and evals/unit_tests/test_analyser.py
- Duolingo jd_text: added the job title

## Next
- step 11: judge for S1-S5
- next prompt version (phase F):
    - exactly one verbatim quote per skill, never joined
    - title = only the role, no company
- then rerun everything and compare against v1/v2
