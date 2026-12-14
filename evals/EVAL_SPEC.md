# 📋 Eval spec: JD analyser

> **Goal of this eval:** find out which of the system prompts v1-v5 (v6 = defense, added later) gives the most **trustworthy** job analysis, measured instead of guessed.
> Realistic evaluation-driven development (EDD): spec → dataset → code checks → 1 judge → calibrate → compare.

---

## 1. What should the JD analyser do?

**Input:** the text of one job description (JD).

**Output:** a `JobAnalysis` (structured JSON, see `backend/models.py`):
- 🏷️ `role`: title, seniority, company, summary
- 🧠 `skills`: name, category, priority, `evidence` (a quote from the JD)
- 📚 `topics`: interview topics with difficulty + example questions
- 📋 `tasks`: responsibilities + frequency

**The user's goal:** "Tell me what this job *really* needs, so I prepare the right things."
→ So the analysis must be **faithful to the JD**: nothing invented, nothing important missing.

### Definitions: skill vs. topic vs. task
- 🧠 **Skill** = an ability the candidate must **have**.
  Test: *"Can someone be good at it?"* → e.g. "Python", "writing well-tested code", "communication"
- 📚 **Topic** = a knowledge area the interviewer will **ask about**.
  Test: *"Can it be the title of an interview round?"* → e.g. "Mentoring & leadership", "System design"
- 📋 **Task** = something the person will **do** on the job (verb + object).
  Test: *"Could it be on a weekly to-do list?"* → e.g. "Respond to incidents", "Review pull requests"
- 💡 Hint from the JD structure: things under *"What you bring"* / *"Requirements"* are usually **skills**, things under *"What you'll do"* are usually **tasks**.

---

## 2. Hard requirements (a run fails if any of these fail)
- ✅ The output parses into `JobAnalysis` (valid JSON, only allowed labels)
- ✅ No invented skills: every `evidence` quote really appears in the JD
- ✅ No invented company: `company` is `null` when the JD doesn't name one
- ✅ The output isn't empty: ≥ 3 skills, ≥ 1 topic, every topic has ≥ 1 question

---

## 3. Riskiest failures (ranked by the user's pain)

1. **Invented skill / misused quote** 🔥🔥🔥
   The user studies something the job doesn't need.
2. **Missed must-have skill** 🔥🔥🔥
   The user is blind to a real requirement.
3. **Wrong priority (must ↔ nice)** 🔥🔥
   The user spends prep time on the wrong things.
4. **Wrong seniority / title / company** 🔥🔥
   Wrong level of prep, looks careless.
5. **Wrong placement (skill ↔ topic ↔ task)** 🔥🔥
   The prep plan mixes "what to know" with "what you'll do", so it's confusing to study from.
6. **Wrong category (technical / tool / soft)** 🔥🔥
   E.g. "Vue.js or React" marked as a tool. The user gets a wrong picture of the skill mix.
7. **"Wrong" difficulty** 🔥
   Subjective, and two humans would disagree.

---

## 4. Criteria

### 🧪 Deterministic (code, `evals/unit_tests/`): cheap, run on every change

**D1 Schema valid**
- Check: the Pydantic parse succeeds (`.parse()` already enforces the `Literal` labels)
- Threshold: 100 % of runs

**D2 Evidence grounded**
- Check: `words_only(evidence) in words_only(jd)` (lowercase, collapse whitespace, strip markdown and punctuation). Punctuation doesn't count, e.g. when the model fixes a typo in the JD, but every word must match in the same order
- Compared against: 📄 JD text
- Threshold: **0 misses per run** (every skill needs a real verbatim quote; paraphrase = fail)

**D3 Company correct**
- Check: expected `null` → output `null`; otherwise case-insensitive *contains* in either direction
- Compared against: 🏷️ hand label
- Threshold: ≥ 90 % of cases

**D4 Title correct**
- Check: **exact match** after removing `(m/w/d)`, `(m/f/d)`, `(gn*)` (+ normalising case/spaces); the label may list **several accepted titles**
- Why not substring: "Designer" would pass for "Senior Product Designer" (false pass)
- Title rule: the title as written in the JD, without company name and location. A specialisation or team that belongs to the title (e.g. ", Subscription Lifecycle") stays in the title (the plain role alone fails)
- Compared against: 🏷️ hand label
- Threshold: ≥ 90 % of cases

**D5 Seniority correct**
- Check: exact match; the label may list **several accepted values**, e.g. `["mid", "senior"]`
- Compared against: 🏷️ hand label
- Threshold: ≥ 80 % of cases

**D6 Not empty**
- Check: ≥ 3 skills, ≥ 1 topic, ≥ 1 task, each topic ≥ 1 question
- Threshold: 100 % of runs

💡 D3–D5 are only deterministic **because we hand-label the expected answer**. Seniority gets a list of accepted values because "5+ years" really is ambiguous; titles can get a list too when a JD uses more than one form.

### ⚖️ Semantic (LLM judge, `evals/judges/`): needs understanding

**S1 Skill Coverage** 🔥🔥🔥
- The judge asks: "Is any **must-have** skill from the JD missing?"
- Reference: 🏷️ hand-labelled must-have list
- Threshold: ≥ 85 % Pass

**S2 Evidence supports skill** 🔥🔥🔥
- The judge asks: "Does each quote actually support the skill it's attached to?"
- Reference: JD text
- Threshold: ≥ 90 % Pass

**S3 Priority correct** 🔥🔥
- The judge asks: "Is each must-have/nice-to-have label justified by the JD wording?"
- Reference: JD text (section headings like *"Requirements"* vs. *"Nice to have"*, markers like "must" / "required" vs. "a plus" / "not a requirement")
- Preference words like "preferred" or "ideally" don't make a requirement optional: "X (preferred) or Y" = X or Y is must-have, X is only the favourite (judge j2, from the iteration 1 calibration)
- Threshold: ≥ 80 % Pass


**S4 Skill Category correct** 🔥🔥 (mid weight)
- The judge asks: "Is each technical/tool/soft label sensible?"
- Reference: the category definitions in the judge prompt (no hand labels: every run has different skills, so labels wouldn't line up)
- Frameworks and libraries (Rails, React, Django) count as tools, the same rule as in the analyser prompt from v2.1 on
- Threshold: ≥ 80 % Pass

**S5 Placement correct (skill / topic / task)** 🔥🔥 (mid weight)
- The judge asks: "Is each item in the right list, following the definitions in section 1?"
- Reference: JD text + the definitions from section 1 (given to the judge in the prompt)
- Pass: no clear misplacement. Borderline items (that fit two lists) don't count as a fail.
- Threshold: ≥ 80 % Pass
- Source: Iteration 1 in `EVAL_LOG.md` (e.g. "incident response" as a skill, "Mentor and lead" missing as a topic)

**Not measured:** difficulty (too subjective, see rank 7). The topic/question quality is left for a later round, if there's time.

---

## 5. Dataset (`evals/datasets/eval_dataset.json`)

**6 cases**: the first 2 from logged app runs (`raw_runs.jsonl`, `source_run_id` set), the other 4 straight from `data/job_descriptions/` (`source_file` set):

1. `tech-gitlab-01`
2. `design-duolingo-01`
3. `data-helloconnect-01`
4. `devops-qorelo-01`
5. `sales-figma-01`
6. `marketing-duolingo-01`

Planned were 8 (incl. German and non-tech JDs). It ended with 6, only tech + business JDs, because labelling takes time.

⚠️ **Strip the metadata header** (🔗 Source, 📍 Location, 🎚️ Seniority) before sending a JD. It's *our* note, and it gives the seniority away, so D5 would be too easy.

**One case looks like this:**
```json
{
  "id": "data-helloconnect-01",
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
🏷️ Martin writes the `expected` labels **by hand, before running any prompt** (no peeking at model output → no bias). Later changes only for real label errors, each one logged in EVAL_LOG.

---

## 6. Judge design
- 🤖 **Model:** a cheap but capable model from a **different family** than the one being tested (e.g. `anthropic/claude-haiku-5.5` judges Google's Gemma). **Why:** to avoid self-preference bias. A tiny local model is too weak to judge reliably, and only calibration (section 7) proves the judge is good enough.
- **Pinned provider:** OpenRouter can send each call to a different upstream (Anthropic, Bedrock, Vertex, Azure ...), which adds noise. So every judge call goes to google-vertex/global without fallbacks. It's the only endpoint my account's zero data retention (ZDR) setting allows. If that ever changes, the judge has to be calibrated again.
- 🌡️ **Temperature 0**, structured output (Pydantic schema).
- 🗳️ **Majority of 3:** every output is judged 3×, the majority decides per criterion. **Why:** even at temperature 0, one run flipped ~5 % of the verdicts on the same output (noise test, iteration 1).
- ✅❌ **Binary Pass/Fail per criterion**, not a 1–10 score. **Why:** easier to calibrate, and humans agree more often.
- 🧠 **Reasoning before the verdict** (a `reason` field comes first in the schema), so the judge thinks it through (CoT) before deciding.
- ✅ **Pass rule:** pass = no clear error, one clear error = fail. Borderline items don't count. The judge lists the failing items (`failed_items`), so you can see *what* failed.
- 📏 **One verdict per criterion** (S1–S5 as separate fields). One call per run keeps it cheap. If a criterion calibrates badly → split it into its own call.
- 🧱 The JD and the analysis go inside delimiters (`<jd>…</jd>`, `<analysis>…</analysis>`), so text inside a JD can't hijack the judge.

---

## 7. Calibration (judge vs. Martin)
1. Run the prompts over the dataset → 12 outputs (2 per prompt)
2. Martin labels S1–S5 by hand: Pass / Fail / N/A + a one-line reason (review app)
3. Compare with the judge:
   - 🎯 Agreement ≥ 80 % per criterion
   - 🚨 **False passes** (the judge says Pass, Martin says Fail) on S1/S2: **target 0**, because they're the dangerous ones
4. Doesn't meet the target → improve the judge prompt (clearer definitions, an example) → re-check. Only **after** that, trust the judge for the comparison.

---

## 8. Prompt comparison (the actual experiment)
- 🔬 **Fixed for the v1-v5 comparison:** model `google/gemma-4-e2b` (local, LM Studio, free), temperature `0.2`, the same 6 cases
  The app default is now `openai/gpt-6-luna` + v6, see EVAL_LOG iteration 4.
- 🔀 **Varied:** only the system prompt (6 versions: v1, v2, v2.1, v3-v5). **Why:** change one thing at a time.
- 📊 **Report:** a table of prompt × criterion pass rates + avg tokens + cost (comparison table written by hand in EVAL_LOG)

**🏆 Winner rule (set BEFORE seeing results, updated 2026-12-11):**
1. Gate: D1–D6 should all pass. If no prompt passes all of them, the prompt(s) with the fewest D fails go on.
2. Highest S1 Skill coverage pass rate.
3. Tie → highest S2 Evidence supports skill, then highest S3 Priority.
4. Still tied → the cheapest prompt (fewest tokens per call).

S4 Category and S5 Placement are still judged (same judge call), but they don't count for the winner. The eval focuses on skills.

🔁 Then improve the winner once (v-next) → re-run the **same** suite → compare.

---

## 9. Budget 💰
≈ 2-8k tokens per call.
- 🏠 Analysis calls on Gemma run locally → **$0**, but slower (local GPU time)
- Analysis calls on luna cost money: ~$0.01 per prompt for all 6 cases
- ⚖️ Judge on Haiku, majority of 3: **≈ $0.15 per 36 outputs**

---

## 10. Known limitations of this eval
- 📉 **6 cases is small:** fine for spotting big differences, but not for proving small ones
- 🎲 **1 run per case:** temperature 0.2 still varies, so ideally repeat the run 2–3× if the budget allows
- 🏷️ **The labels come from one person:** Martin's view of "must-have" is a judgment call too
- ⚖️ **The judge is an LLM:** it can be wrong even after calibration, so spot-check the failures by hand
- 🔤 **Substring check (D2):** reworded quotes fail on purpose (verbatim is required). If a real quote fails because of formatting, fix `normalise()`, not the threshold
- 🧩 **Placement (S5) is fuzzy:** some items really fit two lists, so expect lower judge–human agreement here

---

## 11. Out of scope (on purpose)
DeepEval (parked) · model comparison (only gemma vs. luna on v5/v6) · temperature sweep · topic/question quality (maybe a later round)
