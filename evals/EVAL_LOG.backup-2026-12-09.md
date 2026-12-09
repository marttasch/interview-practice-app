# Iteration 1

## Observe Output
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


## Grade — step 10: code checks (2026-12-09)
Run: gemma-4-e2b (LM Studio) · temp 0.2 · v1 + v2 × 2 cases (tech-gitlab-01, design-duolingo-01)

| prompt | D1 | D2 | D3 | D4 | D5 | D6 |
|---|---|---|---|---|---|---|
| v1 zero-shot | 2/2 | 0/2 | 2/2 | 2/2 | 2/2 | 2/2 |
| v2 zero-shot (structured) | 2/2 | 2/2 | 2/2 | 2/2 | 2/2 | 2/2 |

### Findings
- **D5 Duolingo — fixed (input):** label said senior/lead but "Senior" was not in the JD text. Added the job title to `jd_text` → passes now.
- **D2 Duolingo (v1, 6/6 missed):** every evidence is 2–3 real quotes joined with `;`. Cause: schema `evidence: str` + v1 says nothing about quotes.
  → F: keep v1 as baseline; next prompt version says "exactly ONE verbatim quote, never joined".
- **D2 GitLab (v1, 2/5 missed):** not verbatim — "and" → "with", word order changed ("Vue.js or React (preferred)").
  → Decision: not a hallucination, but not a quote either → **not acceptable**, check stays strict.
- **D2 tolerance:** spec allows max 1 miss per run. If every skill needs a real quote, 0 misses is the only consistent rule.
  → F: change D2 to 0 misses (update EVAL_SPEC). If false fails show up, fix `normalise()`, not the tolerance.
- **v2 > v1 on D2:** v2 asks for "a short VERBATIM quote from the JD", v1 doesn't mention evidence at all.
  ⚠️ Only 2 cases → a signal, not proof.
- **D4 too loose (false pass):** substring match "either way" → "Designer" passes for "Senior Product Designer".
  → F: exact match after `clean_title`, against a list of accepted titles in the label (like D5).
- **D6 too loose:** checks skills, topics, questions — not tasks → `tasks=[]` passes.
  → F: add "≥ 1 task".
- **Note:** green on D4/D6 means little until they're fixed.

### Check changes (decided by Martin, 2026-12-09)
- **D2:** threshold → 0 misses per run (was max 1)
- **D4:** exact match after `clean_title` (was substring "either way"); label may be a list of accepted titles
- **D6:** + "≥ 1 task"
- Updated in `EVAL_SPEC.md` (section 4 + 10) and `evals/unit_tests/test_analyser.py`

### Re-run of the checks (same outputs, new checks)
| prompt | D1 | D2 | D3 | D4 | D5 | D6 |
|---|---|---|---|---|---|---|
| v1 zero-shot | 2/2 | 0/2 | 2/2 | 2/2 | 2/2 | 2/2 |
| v2 zero-shot (structured) | 2/2 | 2/2 | 2/2 | **1/2** | 2/2 | 2/2 |

- **New D4 fail (v2, Duolingo):** title = "Senior Product Designer — Duolingo" (company stuck to the title).
  → Open: prompt fix ("title without company") or accept it in the label?
