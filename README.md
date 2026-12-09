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
    └── judges/                   # LLM judge for semantic checks S1-S5 (work in progress)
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
   uv run python -m evals.run_eval                     # defaults from config.toml
   uv run python -m evals.run_eval --dry-run           # show the plan only
   uv run python -m evals.run_eval --prompts "v2 · zero-shot (structured)"
   uv run python -m evals.run_eval --provider openrouter --model openai/gpt-6-luna
   ```

2. Run the deterministic checks on the saved outputs (free, no API calls):

   ```bash
   uv run pytest evals/unit_tests -q                   # prints a pass-rate table per prompt
   uv run pytest evals/unit_tests -v -k d2             # a single check, verbose
   ```

3. Compare outputs by eye (free, no API calls): JD, expected labels and two
   prompt outputs side by side:

   ```bash
   uv run streamlit run evals/viewer.py
   ```

4. LLM judge (work in progress):

   ```bash
   uv run python -m evals.judges.run_judge
   ```

See `evals/EVAL_SPEC.md` for what each check measures.
