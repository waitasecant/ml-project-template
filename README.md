# template-pkg — one-line pitch

| Metric | This project | Baseline | Notes |
|---|---|---|---|
| Quality (`<metric>`) | 0.xx ± CI | 0.xx (`<baseline>`) | n=…, eval set … |
| Latency p50 / p99 | … ms | … | hardware … |
| Cost | $… / 1k requests | $… | prices as of … |

**Key trade-off:** …

**Demo:** <live URL / Loom> · **Write-up:** <blog link> · **Run locally:** `make up`

## Architecture
## Evaluation
## Failure analysis
See [docs/failure-log.md](docs/failure-log.md).
## Decisions
See [docs/decisions/](docs/decisions/).
## Limitations

---

<!-- Delete everything below this line after initialising a project. -->

## Using this template

1. On GitHub: **Use this template → Create a new repository**, then clone it into `~/personal/` (WSL), so your personal git identity applies.
2. Initialise it:
   ```bash
   uv run python scripts/init_project.py text2sql-agent      # renames template_pkg -> text2sql_agent
   uv lock && make setup && make check
   cp .env.example .env                                     # fill in keys
   ```

### What's included
- `src/template_pkg/llm.py`: OpenAI-compatible client wrapper that logs tokens, cached tokens, latency, TTFT and $ for **every** call to `.llmlogs/calls.jsonl`. Works with Gemini's OpenAI-compatible API, OpenAI, and local vLLM.
  ```python
  from template_pkg.llm import from_env

  llm = from_env(tags={"project": "p2"})
  resp = llm.chat(model="...", messages=[...], tags={"case": "q-001"})
  ```
  `make costs` summarises calls, tokens, $ and latency percentiles by endpoint and model (DuckDB). Prices live in `config/prices.yaml`.
- CI (ruff, pyright, pytest), pre-commit, Dockerfile + Compose (with a commented GPU vLLM service), and `docs/` with a failure log, ADRs and learning notes.

### Make targets
`setup` · `lint` · `fmt` · `test` · `check` · `eval` · `up` / `down` · `costs`
