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
After making D2, D4 and D6 stricter:

| prompt | D1 schema | D2 verbatim | D3 company | D4 title | D5 seniority | D6 not empty |
|---|---|---|---|---|---|---|
| v1 zero-shot | 2/2 | 0/2 | 2/2 | 2/2 | 2/2 | 2/2 |
| v2 zero-shot (structured) | 2/2 | 2/2 | 2/2 | 1/2 | 2/2 | 2/2 |

Before that, D4 and D6 passed things they shouldn't. All green doesn't mean all good.

## Findings
- D2 verbatim, v1: quotes joined with ";" (Duolingo) or reworded (GitLab)
    --> next prompt: exactly one verbatim quote
- D2 verbatim: 1 miss per run allowed makes no sense --> 0 misses
- v2 passes D2 because it asks for a verbatim quote, v1 doesn't (only 2 cases)
- D4 title: substring match too loose ("Designer" passes) --> exact match
- D4 title, v2 Duolingo: "Senior Product Designer — Duolingo"
    --> title = role only, fix in the prompt
- D5 seniority, Duolingo: "Senior" wasn't in the JD text --> added the job title to jd_text
- D6 not empty: tasks=[] passed --> at least 1 task

## Changes
- D2: 0 misses, D4: exact match (label can be a list), D6: at least 1 task
- updated in EVAL_SPEC.md and test_analyser.py
- Duolingo jd_text: added the job title

## Next
- step 11: judge for S1-S5
- prompt v3: one verbatim quote per skill, title = role only

# Iteration 1, part 2: judge + calibration (2026-12-10)

## Setup
- Judge: claude-haiku-5.5, judge prompt j1, ~$0.005 for all 4 outputs
- My labels: 20 rows, done blind in the review app (human_labels.json)

## Results
Agreement judge vs. me:

| | S1 coverage | S2 evidence | S3 priority | S4 category | S5 placement | total |
|---|---|---|---|---|---|---|
| first build | 100 % | 50 % | 50 % | 100 % | 50 % | 70 % |
| after re-checking my labels | 100 % | 100 % | 50 % | 100 % | 100 % | 90 % |
| judge j2, majority of 3 | 100 % | 100 % | 100 % | 75 % | 75 % | 90 % |

--> judge good enough for the prompt comparison, S4/S5 borderline accepted

## Findings
- S1 coverage: 0/4, both prompts miss must-haves
- 3 of 6 disagreements: the judge was right and I missed it --> check my own labels first
- S3 priority: judge reads "Vue.js (preferred) or React" as nice-to-have, I read it as must-have
    --> real judge error, fixed in j2
- S4 category: the judge prompt example "Vue.js or React are tools" comes from the GitLab JD (leakage)
- my reasons are too generic ("all correct", "some missing")
- judge noise: same output, same prompt, temp 0, and ~5-10 % of the verdicts still flip. The flips are the borderline rows.
    --> one judge run isn't enough, majority of 3 now
- S4 category v1 GitLab + S5 placement v2 GitLab still disagree. Both are borderline, OK for now.
- only 2 cases = 4 rows per criterion, one disagreement = -25 %

## Rubric notes
- S1 coverage: Duolingo must-have labels need a rework
- S5 placement GitLab: bad wording

## Changes
- judge j1 --> j2: S3 rule for "preferred" / "ideally" (also in EVAL_SPEC and CRITERIA)
- judge: majority of 3 votes per output, small pause + retry against rate limits (~$0.015 per run)

## Next
- phase F: Duolingo labels, prompt v3 (all must-haves, one quote, title = role only), neutral S4 example
- criteria in one place (single source of truth)
- then scale up to 8 cases
