"""OpenAI-compatible LLM client wrapper that logs tokens, latency, TTFT and cost for every call.

Works with any OpenAI-compatible endpoint (OpenAI, Gemini's OpenAI-compatible API, local vLLM).
Each call appends one JSON line to the log file; query it with DuckDB (see ``costs.py``).
"""

from __future__ import annotations

import json
import os
import threading
import time
import warnings
from collections.abc import Iterator, Mapping
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import yaml
from openai import AsyncOpenAI, OpenAI
from openai.types.chat import ChatCompletion, ChatCompletionChunk
from openai.types.completion_usage import CompletionUsage

DEFAULT_LOG_PATH = Path(".llmlogs/calls.jsonl")
DEFAULT_PRICES_PATH = Path("config/prices.yaml")


@dataclass(frozen=True)
class Price:
    """USD per 1M tokens."""

    input: float
    output: float
    cached_input: float | None = None


class PriceTable:
    def __init__(self, models: Mapping[str, Price], as_of: str | None = None) -> None:
        self.models = dict(models)
        self.as_of = as_of
        self._warned: set[str] = set()

    @classmethod
    def load(cls, path: str | Path = DEFAULT_PRICES_PATH) -> PriceTable:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
        models = {name: Price(**p) for name, p in (data.get("models") or {}).items()}
        as_of = data.get("as_of")
        return cls(models, as_of=str(as_of) if as_of is not None else None)

    def cost(
        self, model: str, input_tokens: int, output_tokens: int, cached_input_tokens: int = 0
    ) -> float | None:
        price = self.models.get(model)
        if price is None:
            if model not in self._warned:
                warnings.warn(f"No price for model {model!r}; cost_usd will be null", stacklevel=3)
                self._warned.add(model)
            return None
        cached_rate = price.input if price.cached_input is None else price.cached_input
        uncached = input_tokens - cached_input_tokens
        total = uncached * price.input + cached_input_tokens * cached_rate
        return (total + output_tokens * price.output) / 1e6


@dataclass
class CallRecord:
    ts: str
    endpoint: str
    model: str
    ok: bool
    latency_ms: float
    ttft_ms: float | None = None
    input_tokens: int | None = None
    cached_input_tokens: int | None = None
    output_tokens: int | None = None
    cost_usd: float | None = None
    prices_as_of: str | None = None
    error: str | None = None
    tags: dict[str, str] = field(default_factory=dict)


class JsonlSink:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def write(self, record: CallRecord) -> None:
        line = json.dumps(asdict(record))
        with self._lock, self.path.open("a", encoding="utf-8") as f:
            f.write(line + "\n")


def _cached_tokens(usage: CompletionUsage) -> int:
    details = usage.prompt_tokens_details
    return (details.cached_tokens or 0) if details is not None else 0


class _LoggedBase:
    def __init__(
        self,
        client: OpenAI | AsyncOpenAI,
        prices: PriceTable,
        log_path: str | Path = DEFAULT_LOG_PATH,
        tags: Mapping[str, str] | None = None,
    ) -> None:
        self.prices = prices
        self.sink = JsonlSink(log_path)
        self.tags = dict(tags or {})
        self.endpoint = urlparse(str(client.base_url)).netloc

    def _record(
        self,
        *,
        model: str,
        start: float,
        ttft_ms: float | None,
        usage: CompletionUsage | None,
        error: BaseException | None,
        tags: Mapping[str, str] | None,
    ) -> CallRecord:
        record = CallRecord(
            ts=datetime.now(UTC).isoformat(),
            endpoint=self.endpoint,
            model=model,
            ok=error is None,
            latency_ms=round((time.perf_counter() - start) * 1000, 2),
            ttft_ms=ttft_ms,
            prices_as_of=self.prices.as_of,
            error=None if error is None else f"{type(error).__name__}: {error}",
            tags={**self.tags, **(tags or {})},
        )
        if usage is not None:
            cached = _cached_tokens(usage)
            record.input_tokens = usage.prompt_tokens
            record.cached_input_tokens = cached
            record.output_tokens = usage.completion_tokens
            record.cost_usd = self.prices.cost(
                model, usage.prompt_tokens, usage.completion_tokens, cached
            )
        self.sink.write(record)
        return record


class LoggedClient(_LoggedBase):
    """Synchronous wrapper. ``chat``/``chat_stream`` take the same kwargs as
    ``client.chat.completions.create`` plus optional per-call ``tags``."""

    def __init__(
        self,
        client: OpenAI,
        prices: PriceTable,
        log_path: str | Path = DEFAULT_LOG_PATH,
        tags: Mapping[str, str] | None = None,
    ) -> None:
        super().__init__(client, prices, log_path, tags)
        self.client = client

    def chat(self, *, tags: Mapping[str, str] | None = None, **kwargs: Any) -> ChatCompletion:
        if kwargs.get("stream"):
            raise ValueError("use chat_stream() for streaming")
        start = time.perf_counter()
        try:
            response: ChatCompletion = self.client.chat.completions.create(**kwargs)
        except Exception as e:
            self._record(
                model=kwargs["model"], start=start, ttft_ms=None, usage=None, error=e, tags=tags
            )
            raise
        self._record(
            model=kwargs["model"],
            start=start,
            ttft_ms=None,
            usage=response.usage,
            error=None,
            tags=tags,
        )
        return response

    def chat_stream(
        self, *, tags: Mapping[str, str] | None = None, **kwargs: Any
    ) -> Iterator[ChatCompletionChunk]:
        kwargs["stream"] = True
        kwargs.setdefault("stream_options", {"include_usage": True})
        start = time.perf_counter()
        ttft_ms: float | None = None
        usage: CompletionUsage | None = None
        error: BaseException | None = None
        try:
            chunk: ChatCompletionChunk
            for chunk in self.client.chat.completions.create(**kwargs):
                if ttft_ms is None and any(
                    c.delta.content or c.delta.tool_calls for c in chunk.choices
                ):
                    ttft_ms = round((time.perf_counter() - start) * 1000, 2)
                if chunk.usage is not None:
                    usage = chunk.usage
                yield chunk
        except Exception as e:
            error = e
            raise
        finally:
            self._record(
                model=kwargs["model"],
                start=start,
                ttft_ms=ttft_ms,
                usage=usage,
                error=error,
                tags=tags,
            )


class AsyncLoggedClient(_LoggedBase):
    """Async wrapper for concurrent eval runs (non-streaming)."""

    def __init__(
        self,
        client: AsyncOpenAI,
        prices: PriceTable,
        log_path: str | Path = DEFAULT_LOG_PATH,
        tags: Mapping[str, str] | None = None,
    ) -> None:
        super().__init__(client, prices, log_path, tags)
        self.client = client

    async def chat(self, *, tags: Mapping[str, str] | None = None, **kwargs: Any) -> ChatCompletion:
        if kwargs.get("stream"):
            raise ValueError("streaming is not supported by AsyncLoggedClient.chat")
        start = time.perf_counter()
        try:
            response: ChatCompletion = await self.client.chat.completions.create(**kwargs)
        except Exception as e:
            self._record(
                model=kwargs["model"], start=start, ttft_ms=None, usage=None, error=e, tags=tags
            )
            raise
        self._record(
            model=kwargs["model"],
            start=start,
            ttft_ms=None,
            usage=response.usage,
            error=None,
            tags=tags,
        )
        return response


def from_env(
    *,
    prices_path: str | Path = DEFAULT_PRICES_PATH,
    log_path: str | Path = DEFAULT_LOG_PATH,
    tags: Mapping[str, str] | None = None,
) -> LoggedClient:
    """Build a LoggedClient from LLM_BASE_URL / LLM_API_KEY (see .env.example)."""
    client = OpenAI(
        base_url=os.environ.get("LLM_BASE_URL"), api_key=os.environ.get("LLM_API_KEY", "EMPTY")
    )
    return LoggedClient(client, PriceTable.load(prices_path), log_path, tags)


def async_from_env(
    *,
    prices_path: str | Path = DEFAULT_PRICES_PATH,
    log_path: str | Path = DEFAULT_LOG_PATH,
    tags: Mapping[str, str] | None = None,
) -> AsyncLoggedClient:
    client = AsyncOpenAI(
        base_url=os.environ.get("LLM_BASE_URL"), api_key=os.environ.get("LLM_API_KEY", "EMPTY")
    )
    return AsyncLoggedClient(client, PriceTable.load(prices_path), log_path, tags)
