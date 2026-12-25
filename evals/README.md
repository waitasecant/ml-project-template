# Evals

- `datasets/`: versioned eval sets as JSONL, one case per line:
  `{"id": "...", "input": {...}, "expected": {...}, "tags": ["..."], "split": "tune|test"}`.
  The `test` split is never used for prompt tuning, few-shot pools, optimisers or training.
- `baselines/`: committed results of reference runs that CI compares against.
- Raw run results go to a local DuckDB file (gitignored).
