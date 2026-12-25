"""Summarise the LLM call log: `uv run python -m template_pkg.costs [log_path]`."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import duckdb

from template_pkg.llm import DEFAULT_LOG_PATH

_SUMMARY_SQL = """
SELECT
    endpoint,
    model,
    count(*) AS calls,
    count(*) FILTER (WHERE NOT ok) AS errors,
    sum(input_tokens) AS input_tokens,
    sum(cached_input_tokens) AS cached_input_tokens,
    sum(output_tokens) AS output_tokens,
    round(sum(cost_usd), 6) AS cost_usd,
    round(quantile_cont(latency_ms, 0.5), 1) AS p50_ms,
    round(quantile_cont(latency_ms, 0.95), 1) AS p95_ms,
    round(quantile_cont(ttft_ms, 0.5), 1) AS ttft_p50_ms
FROM read_json_auto($path, format = 'newline_delimited')
GROUP BY ALL
ORDER BY cost_usd DESC NULLS LAST, calls DESC
"""


def summarize(log_path: str | Path = DEFAULT_LOG_PATH) -> tuple[list[str], list[tuple[Any, ...]]]:
    with duckdb.connect() as con:
        cursor = con.execute(_SUMMARY_SQL, {"path": str(log_path)})
        columns = [d[0] for d in cursor.description or []]
        return columns, cursor.fetchall()


def main() -> None:
    log_path = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_LOG_PATH
    if not log_path.exists():
        print(f"No log at {log_path}")
        return
    columns, rows = summarize(log_path)
    print("\t".join(columns))
    for row in rows:
        print("\t".join("" if v is None else str(v) for v in row))


if __name__ == "__main__":
    main()
