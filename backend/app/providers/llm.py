"""Language model access. The rest of the app depends on LLMClient, not on Gemini."""

import json
import logging
import re
import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

import httpx2

from app.db.models import EMBEDDING_DIMENSIONS

logger = logging.getLogger(__name__)

EMBED_BATCH_SIZE = 100  # Gemini's limit per request
# The free tier allows 30,000 tokens a minute, and rejects a single request above that every
# time. This is about 6,000 tokens of English, and still below the limit for languages with
# a token per character. Smaller requests also leave room for questions in between.
EMBED_BATCH_CHARS = 24_000


class LLMError(Exception):
    """The request failed and repeating it won't help."""


class LLMUnavailable(LLMError):
    """Busy, rate limited, or unreachable. Worth trying again later."""


class LLMQuotaExhausted(LLMUnavailable):
    """The daily quota is used up. Retrying within minutes won't help."""


@dataclass(frozen=True)
class Generation:
    data: dict[str, Any]
    tokens_in: int
    tokens_out: int
    seconds: float = 0  # the successful request only, without waits for rate limits


def embed_batches(texts: Sequence[str]) -> Iterator[Sequence[str]]:
    """Split texts into requests that respect both limits. Order is kept."""
    start = size = 0
    for end, text in enumerate(texts):
        if end > start and (
            end - start == EMBED_BATCH_SIZE or size + len(text) > EMBED_BATCH_CHARS
        ):
            yield texts[start:end]
            start, size = end, 0
        size += len(text)
    if start < len(texts):
        yield texts[start:]


class LLMClient(Protocol):
    def embed_documents(
        self, model: str, texts: Sequence[str], *, title: str
    ) -> list[list[float]]: ...

    def embed_query(self, model: str, text: str) -> list[float]: ...

    def generate_json(
        self, model: str, *, system: str, prompt: str, schema: dict[str, Any]
    ) -> Generation: ...


class GeminiClient:
    """retries and max_wait set how patient to be: a person waiting for an answer needs a
    quick failure, while a background job can sit out a per-minute rate limit."""

    def __init__(
        self,
        api_key: str,
        *,
        retries: int,
        max_wait: float,
        timeout: float = 60,
        base_url: str = "https://generativelanguage.googleapis.com/v1beta",
        transport: httpx2.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._retries = retries
        self._max_wait = max_wait
        self._sleep = sleep
        self._client = httpx2.Client(
            base_url=base_url,
            headers={"x-goog-api-key": api_key},
            timeout=timeout,
            transport=transport,
        )

    def embed_documents(self, model: str, texts: Sequence[str], *, title: str) -> list[list[float]]:
        vectors: list[list[float]] = []
        for batch in embed_batches(texts):
            vectors += self._embed(model, batch, {"taskType": "RETRIEVAL_DOCUMENT", "title": title})
        return vectors

    def embed_query(self, model: str, text: str) -> list[float]:
        return self._embed(model, [text], {"taskType": "RETRIEVAL_QUERY"})[0]

    def _embed(
        self, model: str, texts: Sequence[str], options: dict[str, str]
    ) -> list[list[float]]:
        requests = [
            {
                "model": f"models/{model}",
                "content": {"parts": [{"text": text}]},
                "outputDimensionality": EMBEDDING_DIMENSIONS,
                **options,
            }
            for text in texts
        ]
        body = self._post(f"/models/{model}:batchEmbedContents", {"requests": requests})
        vectors = [item["values"] for item in body.get("embeddings", [])]
        if [len(v) for v in vectors] != [EMBEDDING_DIMENSIONS] * len(texts):
            raise LLMError(f"{model} returned an unexpected number or size of embeddings")
        return vectors

    def generate_json(
        self, model: str, *, system: str, prompt: str, schema: dict[str, Any]
    ) -> Generation:
        body = self._post(
            f"/models/{model}:generateContent",
            {
                "systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": {
                    "responseMimeType": "application/json",
                    "responseJsonSchema": schema,
                },
            },
        )
        candidate = next(iter(body.get("candidates", [])), {})
        reason = candidate.get("finishReason")
        if reason != "STOP":
            raise LLMError(f"{model} gave no complete answer: {reason or 'prompt blocked'}")
        parts = candidate.get("content", {}).get("parts", [])
        text = "".join(part.get("text", "") for part in parts if not part.get("thought"))
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise LLMError(f"{model} returned invalid JSON") from exc
        if not isinstance(data, dict):
            raise LLMError(f"{model} returned JSON that is not an object")
        usage = body.get("usageMetadata", {})
        return Generation(
            data=data,
            tokens_in=usage.get("promptTokenCount", 0),
            # Thinking is billed as output.
            tokens_out=usage.get("candidatesTokenCount", 0) + usage.get("thoughtsTokenCount", 0),
            seconds=body["_seconds"],
        )

    def _post(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        attempt = 0
        while True:
            # Google may suggest a wait of milliseconds that doesn't help. Growing the wait
            # keeps such answers from using up all retries before the minute is over.
            wait = min(2.0**attempt, 30)
            try:
                response = self._client.post(path, json=payload)
            except httpx2.TransportError as exc:
                error: LLMError = LLMUnavailable(f"cannot reach Gemini: {type(exc).__name__}")
            else:
                if response.status_code == 200:
                    body = response.json()
                    body["_seconds"] = response.elapsed.total_seconds()
                    return body
                error, suggested_wait = _read_error(response)
                wait = max(wait, suggested_wait or 0)
            can_retry = isinstance(error, LLMUnavailable) and not isinstance(
                error, LLMQuotaExhausted
            )
            if not can_retry or attempt >= self._retries or wait > self._max_wait:
                raise error
            logger.warning("%s; retrying in %.0fs", error, wait)
            self._sleep(wait)
            attempt += 1


def _read_error(response: httpx2.Response) -> tuple[LLMError, float | None]:
    """Turn an error response into an exception and the wait Google asks for, if any."""
    try:
        error = response.json()["error"]
        message, details = error.get("message", ""), error.get("details", [])
    except (ValueError, KeyError, TypeError, AttributeError):
        message, details = response.text[:200], []
    # Quota errors run over several lines. The one naming the limit and model is useful.
    lines = message.splitlines() or [""]
    line = next((line for line in lines if "limit:" in line), lines[0]).strip("* ")
    text = f"Gemini returned {response.status_code}: {line}"

    if response.status_code == 429:
        violations = [v for d in details for v in d.get("violations", [])]
        if any("PerDay" in v.get("quotaId", "") for v in violations):
            return LLMQuotaExhausted(text), None
    elif response.status_code < 500:
        return LLMError(text), None

    for detail in details:
        if match := re.fullmatch(r"([\d.]+)s", detail.get("retryDelay", "")):
            return LLMUnavailable(text), float(match[1])
    return LLMUnavailable(text), None
