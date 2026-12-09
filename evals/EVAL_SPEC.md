# 📋 Eval spec: Stage 1 (JD analyser)

> **Goal of this eval:** find out which of the 5 system prompts gives the most **trustworthy** job analysis, measured instead of guessed.
> Realistic EDD (see `PLAN.md`): spec → dataset → code checks → 1 judge → calibrate → compare.

---

## 1. What should Stage 1 do?
**Input:** the text of one job description (JD).
**Output:** a `JobAnalysis` (structured JSON, see `backend/models.py`):
- 🏷️ `role`: title, seniority, company, summary
- 🧠 `skills`: name, category, priority, `evidence` (a quote from the JD)
- 📚 `topics`: interview topics with difficulty + example questions
- 📋 `tasks`: responsibilities + frequency

**The user's goal:** "Tell me what this job *really* needs, so I prepare the right things."
→ So the analysis must be **faithful to the JD**: nothing invented, nothing important missing.

## 2. Hard requirements (a run fails if any of these fail)
- ✅ The output parses into `JobAnalysis` (valid JSON, only allowed labels)
- ✅ No invented skills: every `evidence` quote really appears in the JD
- ✅ No invented company: `company` is `null` when the JD doesn't name one
- ✅ The output isn't empty: ≥ 3 skills, ≥ 1 topic, every topic has ≥ 1 question

## 3. Riskiest failures (ranked by the user's pain)

| Rank | Failure | Pain | Why it hurts |
|------|---------|------|--------------|
| 1 | Invented skill / misused quote | 🔥🔥🔥 | The user studies something the job doesn't need |
| 2 | Missed must-have skill | 🔥🔥🔥 | The user is blind to a real requirement |
| 3 | Wrong priority (must ↔ nice) | 🔥🔥 | The user spends prep time on the wrong things |
| 4 | Wrong seniority / title / company | 🔥🔥 | Wrong level of prep, looks careless |
| 5 | Wrong category (technical / tool / soft) | 🔥 | Only cosmetic in the UI |
| 6 | "Wrong" difficulty | 🔥 | Subjective, and two humans would disagree |

---

## 4. Criteria

### 🧪 Deterministic (code, `evals/unit_tests/`): cheap, run on every change

| ID | Criterion | Check | Compared against | Threshold |
|----|-----------|-------|------------------|-----------|
| D1 | Schema valid | Pydantic parse succeeds (`.parse()` already enforces the `Literal` labels) | — | 100 % of runs |
| D2 | Evidence grounded | `normalise(evidence) in normalise(jd)` (lowercase, collapse whitespace, strip markdown `*`/`_`) | 📄 JD text | ≥ 95 % of skills, **0 runs** with > 1 miss |
| D3 | Company correct | expected `null` → output `null`; else case-insensitive *contains* in either direction | 🏷️ hand label | ≥ 90 % of cases |
| D4 | Title correct | after removing `(m/w/d)`, `(m/f/d)`, `(gn*)`: one contains the other | 🏷️ hand label | ≥ 90 % of cases |
| D5 | Seniority correct | exact match; the label may list **several accepted values**, e.g. `["mid", "senior"]` | 🏷️ hand label | ≥ 80 % of cases |
| D6 | Not empty | ≥ 3 skills, ≥ 1 topic, each topic ≥ 1 question | — | 100 % of runs |

💡 D3–D5 are only deterministic **because we hand-label the expected answer**. Seniority gets a list of accepted values because "5+ years" really is ambiguous.

### ⚖️ Semantic (LLM judge, `evals/judges/`): needs understanding

| ID | Criterion | The judge asks… | Reference given to the judge | Threshold |
|----|-----------|-----------------|------------------------------|-----------|
| S1 | Coverage | "Is any **must-have** skill from the JD missing?" | 🏷️ hand-labelled must-have list | ≥ 85 % Pass |
| S2 | Evidence supports skill | "Does each quote actually support the skill it's attached to?" | JD text | ≥ 90 % Pass |
| S3 | Priority correct | "Is each must-have/nice-to-have label justified by the JD wording?" | JD text | ≥ 80 % Pass |
| S4 | Category correct | "Is each technical/tool/soft label sensible?" | — | ≥ 80 % Pass (🔥, low weight) |

**Not measured:** difficulty (too subjective, see rank 6). The topic/question quality is left for v2, if there's time.

---

## 5. Dataset (`evals/datasets/eval_dataset.json`)
**8 cases**, picked from `data/job_descriptions/` for **variety + edge cases** (not just easy ones):

| # | JD | Why it's in the set |
|---|----|---------------------|
| 1 | Junior Analytics Engineer: HelloConnect (HelloFresh) | Tech baseline, company with a parent company |
| 2 | Sr. Frontend Engineer: Celonis | Abbreviated seniority ("Sr.") |
| 3 | Site Reliability Engineer: GitLab | Ambiguous seniority ("Mid to Senior Staff") |
| 4 | (Junior) Security Analyst*in (gn*): CSOC | 🇩🇪 German JD + gender suffix in the title |
| 5 | Sozialarbeiter (m/w/d): Caritas | 🇩🇪 German, non-tech, few "hard" skills |
| 6 | Community Staff Nurse: Dorset HealthCare NHS | Non-tech, seniority as a pay band ("Band 5") |
| 7 | Coordinator for a Medical Project: Med'EqualiTeam | Volunteer role, entry level |
| 8 | 🧪 Synthetic: one JD with the company name removed | Tests "company = null" (anti-hallucination) |

⚠️ **Strip the metadata header** (🔗 Source, 📍 Location, 🎚️ Seniority) before sending a JD. It's *our* note, and it gives the seniority away, so D5 would be too easy.

**One case looks like this:**
```json
{
  "id": "data-ai-01",
  "jd_text": "…the JD text only, without the metadata header…",
  "expected": {
    "title": "Junior Analytics Engineer",
    "company": "HelloConnect",
    "seniority": ["junior"],
    "must_have_skills": ["SQL", "dbt", "Snowflake", "…"]
  },
  "notes": "why this case is interesting"
}
```
🏷️ Martin writes the `expected` labels **by hand, before running any prompt** (no peeking at model output → no bias).

---

## 6. Judge design
- 🤖 **Model:** a cheap model from a **different family** than the one being tested (e.g. `anthropic/claude-haiku-5.5` judges `openai/gpt-6-luna`). **Why:** to avoid self-preference bias.
- 🌡️ **Temperature 0**, structured output (Pydantic schema).
- ✅❌ **Binary Pass/Fail per criterion**, not a 1–10 score. **Why:** easier to calibrate, and humans agree more often.
- 🧠 **Reasoning before the verdict** (a `reason` field comes first in the schema), so the judge thinks it through (CoT) before deciding.
- 📏 **One verdict per criterion** (S1–S4 as separate fields). One call per run keeps it cheap. If a criterion calibrates badly → split it into its own call.
- 🧱 The JD and the analysis go inside delimiters (`<jd>…</jd>`, `<analysis>…</analysis>`), so text inside a JD can't hijack the judge.

## 7. Calibration (judge vs. Martin)
1. Run 1–2 prompts over the dataset → ~10 outputs
2. Martin labels S1–S4 by hand: Pass / Fail / N/A + a one-line reason (spreadsheet)
3. Compare with the judge:
   - 🎯 Agreement ≥ 80 % per criterion
   - 🚨 **False passes** (the judge says Pass, Martin says Fail) on S1/S2: **target 0**, because they're the dangerous ones
4. Doesn't meet the target → improve the judge prompt (clearer definitions, an example) → re-check. Only **after** that, trust the judge for the comparison.

## 8. Prompt comparison (the actual experiment)
- 🔬 **Fixed:** model `openai/gpt-6-luna`, temperature `0.2`, the same 8 cases
- 🔀 **Varied:** only the system prompt (5 versions). **Why:** change one thing at a time.
- 📊 **Report:** a table of prompt × criterion pass rates + avg tokens + cost
- 🏆 **Winner rule (set BEFORE seeing results):**
  1. Must meet all hard requirements (section 2)
  2. Highest pass rate on the 🔥🔥🔥 criteria (D2, S1, S2)
  3. Tie → the other criteria, then the cheaper prompt (fewer tokens)
- 🔁 Then improve the winner once (v-next) → re-run the **same** suite → compare

## 9. Budget 💰
Per run ≈ 2k tokens in + 1.5k out. Luna + Haiku at ~$0.10 / $0.50 per 1M tokens:
- 5 prompts × 8 cases = **40 analysis calls + 40 judge calls ≈ $0.10**
- Even 3 repeat runs (to check variance) stay under **$0.50** ✅

## 10. Known limitations of this eval
- 📉 **8 cases is small:** fine for spotting big differences, but not for proving small ones
- 🎲 **1 run per case:** temperature 0.2 still varies, so ideally repeat the run 2–3× if the budget allows
- 🏷️ **The labels come from one person:** Martin's view of "must-have" is a judgment call too
- ⚖️ **The judge is an LLM:** it can be wrong even after calibration, so spot-check the failures by hand
- 🔤 **Substring check (D2):** may fail on reworded but correct quotes (→ check the misses by hand)

## 11. Out of scope (on purpose)
DeepEval (parked) · model comparison · temperature sweep · Stage 2/3 eval · topic/question quality (maybe v2)
