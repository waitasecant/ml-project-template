import asyncio
import json
from pathlib import Path

import httpx2
import pytest
from openai import AsyncOpenAI, InternalServerError, OpenAI

from template_pkg.costs import summarize
from template_pkg.llm import AsyncLoggedClient, LoggedClient, Price, PriceTable

PRICES = PriceTable({"m": Price(input=1.0, output=2.0, cached_input=0.5)}, as_of="2026-01-01")


def _completion(model: str, prompt: int, completion: int, cached: int) -> dict:
    return {
        "id": "c1",
        "object": "chat.completion",
        "created": 0,
        "model": model,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": "SELECT 1"},
                "finish_reason": "stop",
            }
        ],
        "usage": {
            "prompt_tokens": prompt,
            "completion_tokens": completion,
            "total_tokens": prompt + completion,
            "prompt_tokens_details": {"cached_tokens": cached},
        },
    }


def _chunk(delta: dict, usage: dict | None = None) -> str:
    body = {
        "id": "c1",
        "object": "chat.completion.chunk",
        "created": 0,
        "model": "m",
        "choices": [] if usage else [{"index": 0, "delta": delta, "finish_reason": None}],
        "usage": usage,
    }
    return f"data: {json.dumps(body)}\n\n"


def _client(handler) -> OpenAI:
    transport = httpx2.MockTransport(handler)
    return OpenAI(
        api_key="x",
        base_url="http://llm.test/v1",
        http_client=httpx2.Client(transport=transport),
        max_retries=0,
    )


def _records(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines()]


def test_chat_logs_tokens_and_cost_with_cached_discount(tmp_path: Path) -> None:
    log = tmp_path / "calls.jsonl"
    client = _client(lambda req: httpx2.Response(200, json=_completion("m", 1000, 500, 400)))
    llm = LoggedClient(client, PRICES, log, tags={"project": "p2"})

    llm.chat(model="m", messages=[{"role": "user", "content": "q"}], tags={"case": "1"})

    (rec,) = _records(log)
    assert rec["ok"] is True
    tokens = (rec["input_tokens"], rec["cached_input_tokens"], rec["output_tokens"])
    assert tokens == (1000, 400, 500)
    # 600 uncached * $1 + 400 cached * $0.5 + 500 out * $2, per 1M tokens
    assert rec["cost_usd"] == pytest.approx(1.8e-3)
    assert rec["endpoint"] == "llm.test"
    assert rec["prices_as_of"] == "2026-01-01"
    assert rec["tags"] == {"project": "p2", "case": "1"}


def test_unknown_model_logs_null_cost_and_warns(tmp_path: Path) -> None:
    log = tmp_path / "calls.jsonl"
    client = _client(lambda req: httpx2.Response(200, json=_completion("other", 10, 5, 0)))
    llm = LoggedClient(client, PRICES, log)

    with pytest.warns(UserWarning, match="No price for model 'other'"):
        llm.chat(model="other", messages=[{"role": "user", "content": "q"}])

    (rec,) = _records(log)
    assert rec["cost_usd"] is None
    assert rec["input_tokens"] == 10


def test_failed_call_is_logged_and_reraised(tmp_path: Path) -> None:
    log = tmp_path / "calls.jsonl"
    client = _client(lambda req: httpx2.Response(500, json={"error": {"message": "boom"}}))
    llm = LoggedClient(client, PRICES, log)

    with pytest.raises(InternalServerError):
        llm.chat(model="m", messages=[{"role": "user", "content": "q"}])

    (rec,) = _records(log)
    assert rec["ok"] is False
    assert rec["error"].startswith("InternalServerError")
    assert rec["cost_usd"] is None


def test_stream_records_ttft_and_final_usage(tmp_path: Path) -> None:
    log = tmp_path / "calls.jsonl"
    seen_body: dict = {}

    def handler(req: httpx2.Request) -> httpx2.Response:
        seen_body.update(json.loads(req.content))
        sse = (
            _chunk({"role": "assistant"})
            + _chunk({"content": "SELECT"})
            + _chunk({"content": " 1"})
            + _chunk({}, usage={"prompt_tokens": 20, "completion_tokens": 2, "total_tokens": 22})
            + "data: [DONE]\n\n"
        )
        return httpx2.Response(200, text=sse, headers={"content-type": "text/event-stream"})

    llm = LoggedClient(_client(handler), PRICES, log)
    text = "".join(
        c.choices[0].delta.content or ""
        for c in llm.chat_stream(model="m", messages=[{"role": "user", "content": "q"}])
        if c.choices
    )

    assert text == "SELECT 1"
    assert seen_body["stream_options"] == {"include_usage": True}
    (rec,) = _records(log)
    assert rec["ttft_ms"] is not None and rec["ttft_ms"] <= rec["latency_ms"]
    assert (rec["input_tokens"], rec["output_tokens"]) == (20, 2)
    assert rec["cost_usd"] == pytest.approx((20 * 1.0 + 2 * 2.0) / 1e6)


def test_async_chat_logs(tmp_path: Path) -> None:
    log = tmp_path / "calls.jsonl"
    transport = httpx2.MockTransport(
        lambda req: httpx2.Response(200, json=_completion("m", 8, 4, 0))
    )
    client = AsyncOpenAI(
        api_key="x",
        base_url="http://llm.test/v1",
        http_client=httpx2.AsyncClient(transport=transport),
        max_retries=0,
    )
    llm = AsyncLoggedClient(client, PRICES, log)

    async def run() -> None:
        await asyncio.gather(
            *(llm.chat(model="m", messages=[{"role": "user", "content": "q"}]) for _ in range(5))
        )

    asyncio.run(run())

    assert len(_records(log)) == 5


def test_summarize_aggregates_by_model(tmp_path: Path) -> None:
    log = tmp_path / "calls.jsonl"
    client = _client(lambda req: httpx2.Response(200, json=_completion("m", 100, 10, 0)))
    llm = LoggedClient(client, PRICES, log)
    for _ in range(3):
        llm.chat(model="m", messages=[{"role": "user", "content": "q"}])

    columns, rows = summarize(log)

    row = dict(zip(columns, rows[0], strict=True))
    assert (row["model"], row["calls"], row["input_tokens"]) == ("m", 3, 300)
    assert row["cost_usd"] == pytest.approx(3 * (100 * 1.0 + 10 * 2.0) / 1e6)
