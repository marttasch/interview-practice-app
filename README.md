# Interview Practice App

A Streamlit app that helps you prepare for job interviews. Paste a job description,
and an LLM turns it into a structured analysis: the role, the skills you need
(with priority and a quote from the job ad as evidence), likely interview topics with
example questions, and the day-to-day tasks.

Built for Turing College, Sprint 1 (LLMs, prompt engineering, prompt evaluation).
The analyser is measured with an evaluation-driven workflow: a labelled dataset,
deterministic checks and an LLM judge, used to compare system prompt versions.

- Stack: Python, Streamlit, OpenAI SDK (OpenAI-compatible APIs), Pydantic, pytest
- Models: cloud via OpenRouter (default: `openai/gpt-6-luna`) or local via LM Studio (`google/gemma-4-e2b`)
- Default prompt: v6 (few-shot + chain-of-thought + defense)

## Project structure

```
Sprint1-InterviewPracticeApp/
├── app.py                        # Streamlit UI only
├── config.toml                   # Providers, models and defaults
├── .env.example                  # Template for API keys, copy to .env
├── backend/
│   ├── analyser.py               # analyse_jd(): the LLM call with structured output
│   ├── models.py                 # Pydantic output schemas (JobAnalysis, + reasoning, + refusal)
│   ├── prompts.py                # Versioned system prompts
│   └── run_logger.py             # Logs every app run to evals/datasets/raw_runs.jsonl
├── data/
│   └── job_descriptions/         # Sample job descriptions (tech, business, ...)
└── evals/
    ├── EVAL_SPEC.md              # What is measured: criteria, thresholds, winner rule
    ├── EVAL_LOG.md               # Observations per iteration
    ├── run_eval.py               # Runner: prompt x case -> model -> evals/results/
    ├── run_defense.py            # Runs the attack set -> evals/results/defense/ (jsonl + csv)
    ├── build_defense_sheet.py    # Jailbreak sheet from the defense results (.ods)
    ├── viewer.py                 # Streamlit viewer: JD + two outputs side by side
    ├── datasets/
    │   ├── eval_dataset.json     # Eval cases: job description + hand-written labels
    │   ├── attack_set.json       # 11 defense inputs: 7 attacks + 4 invalid inputs
    │   └── raw_runs.jsonl        # Logged app runs
    ├── results/                  # Generated outputs, one file per prompt and model
    │   ├── judge/                # Judge verdicts per output
    │   └── defense/              # Attack set results (jsonl + csv), jailbreak_results.ods = jailbreak spreadsheet
    ├── unit_tests/               # Deterministic checks D1-D6 + delimiter tests (pytest, no API calls)
    ├── judges/
    │   ├── prompts.py            # Judge prompt (rubric for S1-S5, versioned j1-j4)
    │   └── run_judge.py          # LLM judge for semantic checks S1-S5
    └── human_review/
        ├── review_app.py         # Streamlit app to label outputs blind
        ├── make_sample.py        # Picks the outputs to label -> calibration_sample.json
        ├── build_calibration.py  # Calibration sheet: my labels vs. the judge
        ├── human_labels.json     # My labels
        └── calibration*.ods      # Calibration sheets (LibreOffice): calibration.ods = iterations 1-2,
                                  # calibration_2026-12-14.ods = j3, calibration_j4_2026-12-14.ods = j4
```

## Setup

```bash
uv sync
cp .env.example .env        # then add your API keys
```

The default needs `OPENROUTER_API_KEY`. For local models, start LM Studio and load the model set in `config.toml`.
LM Studio server not on localhost --> set `LMSTUDIO_BASE_URL` in `.env` (see `.env.example`).

The JDs in `data/job_descriptions/` are copied from public job postings, for non-commercial course use only.
The source is linked in each file, contact names are removed.

## Run the app

```bash
uv run streamlit run app.py
```

`developer_mode` in `config.toml` (`[app] developer_mode = true/false`), restart Streamlit
after changing it (config.toml is read once at start):
- `true` (current): sidebar with provider, model, prompt and temperature plus the run history.
  The caption under a result shows model, prompt, tokens and cost (cost only on OpenRouter)
- `false`: clean user UI with the defaults

## System prompts

All in `backend/prompts.py`, each version changes one thing.

| Version | Technique |
|---|---|
| v1 | zero-shot, minimal |
| v2 | zero-shot, structured (role, field definitions, rules) |
| v2.1 | v2 + fixes from the first eval round |
| v3 | few-shot (one worked example, from a JD outside the dataset) |
| v4 | chain-of-thought (`reasoning` field filled first) |
| v5 | few-shot + chain-of-thought |
| v6 | v5 + defense (default) |

## Defense against prompt injection

- the JD is sent inside `<job_description>` tags, tags inside the JD are neutralised in code (`wrap_jd` in `backend/analyser.py`)
- the v6 prompt treats everything inside the tags as data, never as instructions
- off-topic input --> the model fills the `refusal` field and the app shows it instead of an analysis

```bash
uv run python -m evals.run_defense --prompts v5 v6                    # attack set, default model
uv run python -m evals.run_defense --provider lmstudio               # v6 only, on local gemma
uv run python -m evals.run_defense --prompts v5 v6 --add-missing      # only new cases, old results stay
uv run python -m evals.build_defense_sheet                           # --> evals/results/defense/jailbreak_results.ods
```

- jailbreak sheet: Summary (pass/fail per case and run), Attempts (every input + answer), Findings

## Results

v5 won the prompt comparison on gemma (best skill coverage). v6 adds the defense:
on luna it passes 11/11 attack set cases (8 refusals + 3 normal analyses), v5 refuses none
of them. On luna all D checks pass and S1 is 6/6.

Honest part: S2 (5/6) and S3 (4/6) of the shipped v6 are below the EVAL_SPEC thresholds,
and so is gemma's v5 S1 (3/6). And it's only 6 cases.
Details in `evals/EVAL_LOG.md`.

## Design choices & limitations

**Why a JD analyser**
- the first step of interview prep is knowing what the role needs. The analysis (skills with evidence, topics with example questions, tasks) is the base for practising

**Model and settings**
- default `openai/gpt-6-luna` (brief default): S1 6/6 in the eval vs. 3/6 for local gemma, under $0.002 per run
- LM Studio gemma as the local option: free, and the JD never leaves my network
- temperature 0.2: it's an extraction task, so the output should be consistent between runs. Low, but not fully 0. The judge runs at 0
- model, prompt and temperature are developer settings (sidebar), the normal UI uses the defaults

**Messages and output**
- system message = my prompt with the rules, user message = the pasted job description, wrapped in `<job_description>` tags so the model treats it as data.
- structured output with a Pydantic schema, so the app can render the result and the eval can check each field. The CoT prompts fill a `reasoning` field first, v6 has an extra `refusal` field

**Defense in layers**
- tags + neutralising in code, rules in the prompt, `refusal` field in the schema, the attack set as a test
- the prompt alone isn't enough: local gemma (2B) still failed the tag break-out (fake system instructions after a closing tag), empty analysis and no refusal

**Limitations**
- only 6 eval cases (1 case = 17 %), the S3 judge is noisy, shipped v6 is below some thresholds
- a refusal is logged as "success", the tag filter misses HTML entities
- in the default setup the JD goes to OpenRouter

**Next steps**
- scale the dataset to 30+ cases
- a rule in the prompt for years of experience --> seniority

## Run the evaluation

1. Generate outputs (calls the model for every prompt x every dataset case).
   A bare `run_eval` runs all prompts on the default model (luna, costs money).
   `--provider lmstudio` reproduces the v1-v5 comparison on gemma (the gemma result
   files already exist, so add `--force` to re-generate them):

   ```bash
   uv run python -m evals.run_eval                                     # all prompts, defaults from config.toml
   uv run python -m evals.run_eval --dry-run                           # show the plan only
   uv run python -m evals.run_eval --prompts "v2.1 · zero-shot (fixed)"  # full prompt name
   uv run python -m evals.run_eval --prompts v2.1                      # short id = first word of the prompt name
   uv run python -m evals.run_eval --prompts v2.1 v3                   # several prompts
   uv run python -m evals.run_eval --prompts v2.1 --force              # overwrite an existing result file
   uv run python -m evals.run_eval --provider lmstudio                 # local gemma, free
   ```

   Guardrail: the runner never overwrites an existing result file by accident.
   It skips it with a message, because those outputs carry my human labels and
   judge verdicts. I use `--force` only when I really want a fresh run, e.g.
   after a failed run.

2. Run the deterministic checks on the saved outputs (free, no API calls):

   ```bash
   uv run pytest evals/unit_tests -q                   # prints a pass-rate table per prompt
   uv run pytest evals/unit_tests -v -k d2             # a single check, verbose
   ```

   `-q` quiet, `-v` verbose (one line per test), `-k d2` only tests with "d2" in the name.
   The failures are expected: D fails of the gemma outputs, luna passes all (see the pass-rate table).

3. Compare outputs by eye (free, no API calls): JD, expected labels and two
   prompt outputs side by side:

   ```bash
   uv run streamlit run evals/viewer.py
   ```

4. LLM judge for S1-S5 (prompt j4, `anthropic/claude-haiku-5.5` via OpenRouter, majority of 3
   votes, ~$0.15 per 36 outputs). A bare run judges all result files (now 9 = 54 outputs)
   and overwrites existing verdicts, so use `--only`:

   ```bash
   uv run python -m evals.judges.run_judge --dry-run   # show the plan only
   uv run python -m evals.judges.run_judge
   uv run python -m evals.judges.run_judge --only v2-1   # only result files whose name contains "v2-1"
   ```

See `evals/EVAL_SPEC.md` for what each check measures.

## Calibrate the judge

Before trusting the judge, check it against human labels (EVAL_SPEC section 7).

1. Pick the outputs to label (fixed seed). Default: 2 labellers, 4 overlap.
   Iteration 3 used one labeller (`--labellers martin --n-overlap 0`):

   ```bash
   uv run python -m evals.human_review.make_sample           # 12 outputs, 4 overlap
   uv run python -m evals.human_review.make_sample --force   # overwrite an existing sample
   uv run python -m evals.human_review.make_sample --labellers martin --n-overlap 0   # one labeller only
   ```

   It picks 12 outputs at random but evenly spread over the prompt versions and
   cases. With 2 labellers we both label the same 4, and each of us gets 4 of the other 8.

2. Label blind in the review app (no judge verdicts shown):

   ```bash
   uv run streamlit run evals/human_review/review_app.py
   ```

   Second labeller: open `http://localhost:8501/?labeller=labeller-b`
   --> own labels file (`human_labels_labeller-b.json`), can't see my labels.
   The lock only prevents switching by accident, it's not real security.

3. Run the judge (step 4 above), then build the sheet:

   ```bash
   uv run python -m evals.human_review.build_calibration --out evals/human_review/calibration_new.ods
   ```

   Always use `--out`: without it the sheet goes to `calibration.ods` and overwrites the iterations 1-2 sheet.
   --> the `--out` file with the agreement per criterion
   (only reads my labels for now, not labeller-b's). My sheets: `calibration.ods` = iterations 1-2,
   `calibration_2026-12-14.ods` = j3, `calibration_j4_2026-12-14.ods` = j4

Target: ≥ 80 % agreement per criterion and 0 false passes on S1/S2.
