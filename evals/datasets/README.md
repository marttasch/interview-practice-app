# 📦 Datasets
- `raw_runs.jsonl`: written automatically by the app (`backend/run_logger.py`), one run per line. Pretty view: `jq . raw_runs.jsonl`
- `eval_dataset.json`: curated cases (JD input + hand-written `expected` labels), picked from `raw_runs.jsonl` (EDD step 3). Iteration 1 = 2 cases.
