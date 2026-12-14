# 📦 Datasets
- `raw_runs.jsonl`: written automatically by the app (`backend/run_logger.py`), one run per line. Pretty view: `jq . raw_runs.jsonl`
- `eval_dataset.json`: curated cases (JD input + hand-written `expected` labels) (EDD step: curated dataset). Now 6 cases: 2 from logged app runs in `raw_runs.jsonl` (`source_run_id`), 4 straight from `data/job_descriptions/` (`source_file`).
- `attack_set.json`: 11 defense cases: 7 attacks + control (5 refuse, 2 analyse) and 4 invalid inputs (whitespace, gibberish, a CV --> refuse, a German JD --> analyse).
