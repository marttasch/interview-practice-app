# Interview Practice App

A Streamlit app that helps you prepare for job interviews. Paste a job description,
and an LLM turns it into a structured analysis: the role, the skills you need
(with priority and a quote from the job ad as evidence), likely interview topics with
example questions, and the day-to-day tasks.

Built for Turing College, Sprint 1 (LLMs, prompt engineering, prompt evaluation).
The analyser is measured with an evaluation-driven workflow: a labelled dataset,
deterministic checks and an LLM judge, used to compare system prompt versions.

- Stack: Python, Streamlit, OpenAI SDK (OpenAI-compatible APIs), Pydantic, pytest
- Models: local via LM Studio (default: `google/gemma-4-e2b`) or cloud via OpenRouter

## Project structure

```
Sprint1-InterviewPracticeApp/
├── app.py                        # Streamlit UI only
├── config.toml                   # Providers, models and defaults
├── .env.example                  # Template for API keys, copy to .env
├── backend/
│   ├── analyser.py               # analyse_jd(): the LLM call with structured output
│   ├── models.py                 # Pydantic schema of the output (JobAnalysis)
│   ├── prompts.py                # Versioned system prompts
│   └── run_logger.py             # Logs every app run to evals/datasets/raw_runs.jsonl
├── data/
│   └── job_descriptions/         # Sample job descriptions
└── evals/
    ├── EVAL_SPEC.md              # What is measured: criteria, thresholds, winner rule
    ├── EVAL_LOG.md               # Observations per iteration
    ├── run_eval.py               # Runner: prompt x case -> model -> evals/results/
    ├── viewer.py                 # Streamlit viewer: JD + two outputs side by side
    ├── datasets/
    │   ├── eval_dataset.json     # Eval cases: job description + hand-written labels
    │   └── raw_runs.jsonl        # Logged app runs
    ├── results/                  # Generated outputs, one file per prompt and model
    ├── unit_tests/               # Deterministic checks D1-D6 (pytest, no API calls)
    ├── judges/                   # LLM judge for semantic checks S1-S5
    └── human_review/
        ├── review_app.py         # Streamlit app to label outputs blind
        ├── make_sample.py        # Picks the outputs to label (calibration sample)
        ├── build_calibration.py  # Calibration sheet: my labels vs. the judge
        ├── human_labels.json     # My labels
        └── calibration.ods       # Calibration sheet (LibreOffice)
```

## Setup

```bash
uv sync
cp .env.example .env        # then add your API keys
```

For local models, start LM Studio and load the model set in `config.toml`.

## Run the app

```bash
uv run streamlit run app.py
```

Set `developer_mode = true` in `config.toml` to get the sidebar with provider,
model, prompt and temperature settings plus the run history.

## Run the evaluation

1. Generate outputs (calls the model for every prompt x every dataset case):

   ```bash
   uv run python -m evals.run_eval                                     # all prompts, defaults from config.toml
   uv run python -m evals.run_eval --dry-run                           # show the plan only
   uv run python -m evals.run_eval --prompts "v2.1 · zero-shot (fixed)"  # full prompt name
   uv run python -m evals.run_eval --prompts v2.1                      # short id = first word of the prompt name
   uv run python -m evals.run_eval --prompts v2.1 v3                   # several prompts
   uv run python -m evals.run_eval --prompts v2.1 --force              # overwrite an existing result file
   uv run python -m evals.run_eval --provider openrouter --model openai/gpt-6-luna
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

3. Compare outputs by eye (free, no API calls): JD, expected labels and two
   prompt outputs side by side:

   ```bash
   uv run streamlit run evals/viewer.py
   ```

4. LLM judge for S1-S5 (`anthropic/claude-haiku-5.5` via OpenRouter, majority of 3
   votes, ~$0.015 for 4 outputs):

   ```bash
   uv run python -m evals.judges.run_judge --dry-run   # show the plan only
   uv run python -m evals.judges.run_judge
   uv run python -m evals.judges.run_judge --only v2-1   # only result files whose name contains "v1"
   ```

See `evals/EVAL_SPEC.md` for what each check measures.

## Calibrate the judge

Before trusting the judge, check it against human labels (EVAL_SPEC section 7).

1. Pick the outputs to label (fixed seed, split between two labellers):

   ```bash
   uv run python -m evals.human_review.make_sample           # 12 outputs, 4 overlap
   uv run python -m evals.human_review.make_sample --force   # overwrite an existing sample
   ```

   It picks 12 outputs at random but evenly spread over the prompt versions and
   cases. We both label the same 4, and each of us gets 4 of the other 8.

2. Label blind in the review app (no judge verdicts shown):

   ```bash
   uv run streamlit run evals/human_review/review_app.py
   ```

   Second labeller: open `http://localhost:8501/?labeller=labeller-b`
   --> own labels file (`human_labels_labeller-b.json`), can't see my labels.
   The lock only prevents switching by accident, it's not real security.

3. Run the judge (step 4 above), then build the sheet:

   ```bash
   uv run python -m evals.human_review.build_calibration
   ```

   --> `evals/human_review/calibration.ods` with the agreement per criterion
   (only reads my labels for now, not labeller-b's)

Target: ≥ 80 % agreement per criterion and 0 false passes on S1/S2.
