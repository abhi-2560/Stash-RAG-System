import json

import fake_gemini
import httpx2
import pytest

from app.db.models import EMBEDDING_DIMENSIONS
from app.providers.llm import GeminiClient, LLMError, LLMQuotaExhausted, LLMUnavailable
from app.providers.storage import LocalStorage


class Gemini:
    """Plays back responses and records requests and waits."""

    def __init__(self, *responses, retries: int = 2, max_wait: float = 60) -> None:
        self.responses = list(responses)
        self.requests: list[dict] = []
        self.waits: list[float] = []
        self.client = GeminiClient(
            "key",
            retries=retries,
            max_wait=max_wait,
            transport=httpx2.MockTransport(self.handle),
            sleep=self.waits.append,
        )

    def handle(self, request: httpx2.Request) -> httpx2.Response:
        assert request.headers["x-goog-api-key"] == "key" and "key=" not in str(request.url)
        base, _, method = str(request.url).rpartition(":")
        assert base == "https://generativelanguage.googleapis.com/v1beta/models/m"
        assert method in ("batchEmbedContents", "generateContent", "streamGenerateContent?alt=sse")
        body = json.loads(request.content)
        self.requests.append(body)
        response = self.responses.pop(0) if self.responses else None
        if isinstance(response, Exception):
            raise response
        if response is None:  # embeddings for whatever was asked
            items = [{"values": [1.0] * EMBEDDING_DIMENSIONS} for _ in body["requests"]]
            return httpx2.Response(200, json={"embeddings": items})
        if isinstance(response, bytes):
            return httpx2.Response(200, content=response)
        return httpx2.Response(response[0], json=response[1])

    def generate(self):
        return self.client.generate_json("m", system="s", prompt="p", schema={})


def answer(text: str, reason: str = "STOP") -> tuple[int, dict]:
    parts = [{"text": "thinking", "thought": True}, {"text": text}]
    usage = {"promptTokenCount": 7, "candidatesTokenCount": 2, "thoughtsTokenCount": 3}
    candidate = {"content": {"parts": parts}, "finishReason": reason}
    return 200, {"candidates": [candidate], "usageMetadata": usage}


def rate_limit(quota: str, delay: str = "7s") -> tuple[int, dict]:
    details = [{"violations": [{"quotaId": quota}]}, {"retryDelay": delay}]
    return 429, {"error": {"message": "slow down", "details": details}}


def test_generate_json() -> None:
    result = Gemini(answer('{"a": 1}')).generate()
    assert (result.data, result.tokens_in, result.tokens_out) == ({"a": 1}, 7, 5)


@pytest.mark.parametrize(
    "response",
    [
        answer("not json"),
        answer("[1]"),
        answer('{"a": 1}', reason="MAX_TOKENS"),
        answer("", reason="SAFETY"),
        (200, {"promptFeedback": {"blockReason": "SAFETY"}}),
        (400, {"error": {"message": "bad request"}}),
    ],
)
def test_useless_responses_fail_without_retrying(response) -> None:
    gemini = Gemini(response)
    with pytest.raises(LLMError) as error:
        gemini.generate()
    assert not isinstance(error.value, LLMUnavailable)
    assert gemini.waits == []


def test_waits_as_long_as_google_asks() -> None:
    gemini = Gemini(rate_limit("PerMinute"), (503, {}), httpx2.ConnectError("x"), answer("{}"))
    gemini.client._retries = 3
    assert gemini.generate().data == {}
    assert gemini.waits == [7, 2, 4]


def test_gives_up_after_retries_or_when_the_wait_is_too_long() -> None:
    gemini = Gemini(*[(503, {})] * 3)
    with pytest.raises(LLMUnavailable):
        gemini.generate()
    assert len(gemini.requests) == 3

    impatient = Gemini(rate_limit("PerMinute", "30s"), max_wait=3)
    with pytest.raises(LLMUnavailable):
        impatient.generate()
    assert impatient.waits == []


def test_tiny_suggested_waits_still_outlast_the_minute() -> None:
    """Google sometimes suggests milliseconds. Following that used up every retry in seconds."""
    gemini = Gemini(*[rate_limit("PerMinute", "0.2s")] * 8, answer("{}"), retries=8)
    assert gemini.generate().data == {}
    assert sum(gemini.waits) > 60


def test_daily_quota_is_not_retried() -> None:
    gemini = Gemini(rate_limit("EmbedRequestsPerDayPerProject-FreeTier"))
    with pytest.raises(LLMQuotaExhausted):
        gemini.generate()
    assert gemini.waits == []


def test_embeddings_are_sent_in_batches() -> None:
    gemini = Gemini()
    assert len(gemini.client.embed_documents("m", ["x"] * 230, title="T")) == 230
    assert [len(r["requests"]) for r in gemini.requests] == [100, 100, 30]
    first = gemini.requests[0]["requests"][0]
    assert (first["taskType"], first["title"]) == ("RETRIEVAL_DOCUMENT", "T")
    assert first["outputDimensionality"] == EMBEDDING_DIMENSIONS

    gemini.client.embed_query("m", "q")
    assert gemini.requests[-1]["requests"][0]["taskType"] == "RETRIEVAL_QUERY"


@pytest.mark.parametrize("items", [[], [{"values": [1.0] * 3}]])
def test_unexpected_embeddings_are_rejected(items) -> None:
    with pytest.raises(LLMError):
        Gemini((200, {"embeddings": items})).client.embed_query("m", "q")


def test_storage(storage: LocalStorage) -> None:
    storage.write("t/docs/1/a.md", b"one")
    storage.write("t/docs/1/a.md", b"two")
    assert storage.read("t/docs/1/a.md") == b"two"
    storage.delete_dir("t/docs/1")
    storage.delete_dir("t/docs/1")
    with pytest.raises(FileNotFoundError):
        storage.read("t/docs/1/a.md")


@pytest.mark.parametrize("path", ["../x", "/etc/passwd", "t/../../x", "", "."])
def test_storage_stays_in_its_folder(storage: LocalStorage, path: str) -> None:
    for action in (storage.read, storage.delete_dir, lambda p: storage.write(p, b"")):
        with pytest.raises(ValueError):
            action(path)


def test_large_documents_fit_the_free_tiers_token_limit(monkeypatch) -> None:
    """Google rejects any single request above 30,000 tokens a minute, however often it is
    repeated. 100 full-size chunks in one request are above it."""
    monkeypatch.setattr(fake_gemini, "TOKENS_PER_MINUTE", 30_000)
    clock = [1000.0]
    monkeypatch.setattr(fake_gemini.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(fake_gemini, "spent", [])

    def handle(request: httpx2.Request) -> httpx2.Response:
        result = fake_gemini.embed_batch(json.loads(request.content))
        if isinstance(result, dict):
            return httpx2.Response(200, json=result)
        return httpx2.Response(result.status_code, content=result.body)

    def sleep(seconds: float) -> None:
        clock[0] += seconds

    client = GeminiClient(
        "key", retries=8, max_wait=70, transport=httpx2.MockTransport(handle), sleep=sleep
    )
    chunks = [f"{n} " + "x" * 1590 for n in range(400)]
    vectors = client.embed_documents("m", chunks, title="T")
    assert vectors == [fake_gemini.embed(chunk) for chunk in chunks]  # all of them, in order
    assert clock[0] - 1000 < 6 * 60  # 152,000 tokens need at least five minutes


# --- Streaming ---


def events(*texts: str, reason: str | None = "STOP") -> bytes:
    bodies = [{"candidates": [{"content": {"parts": [{"text": text}]}}]} for text in texts]
    bodies.append(
        {
            "candidates": [{"content": {"parts": [{"text": ""}]}} | {"finishReason": reason}],
            "usageMetadata": {"promptTokenCount": 7, "candidatesTokenCount": 2},
        }
    )
    return "".join(f"data: {json.dumps(body)}\r\n\r\n" for body in bodies).encode()


def stream(gemini: Gemini) -> tuple[list[str], object]:
    chunks, steps = [], gemini.client.stream_json("m", system="s", prompt="p", schema={})
    while True:
        try:
            chunks.append(next(steps))
        except StopIteration as done:
            return chunks, done.value


def test_stream_json() -> None:
    chunks, result = stream(Gemini(events('{"a":', " 1}")))
    assert chunks == ['{"a":', '{"a": 1}']
    assert (result.data, result.tokens_in, result.tokens_out) == ({"a": 1}, 7, 2)


def test_a_stream_is_retried_until_it_starts() -> None:
    gemini = Gemini(rate_limit("PerMinute"), httpx2.ConnectError("x"), events('{"a": 1}'))
    assert stream(gemini)[1].data == {"a": 1}
    assert gemini.waits == [7, 2]


def test_a_stream_is_not_retried_once_text_arrived() -> None:
    class Breaks(httpx2.SyncByteStream):
        def __iter__(self):
            yield events("{").split(b"\r\n\r\n")[0] + b"\r\n\r\n"
            raise httpx2.ReadError("gone")

    gemini = Gemini()
    gemini.client._client._transport = httpx2.MockTransport(
        lambda request: httpx2.Response(200, stream=Breaks())
    )
    with pytest.raises(LLMUnavailable):
        stream(gemini)
    assert gemini.waits == []


@pytest.mark.parametrize("reason", ["MAX_TOKENS", "SAFETY", None])
def test_a_stream_that_ends_early_is_an_error(reason) -> None:
    with pytest.raises(LLMError):
        stream(Gemini(events('{"a": 1}', reason=reason)))


BUSY = b'data: {"error": {"code": 503, "message": "high demand", "status": "UNAVAILABLE"}}\r\n\r\n'


def test_busy_in_the_middle_of_a_stream() -> None:
    started = events('{"a":').split(b"\r\n\r\n")[0] + b"\r\n\r\n"
    gemini = Gemini(started + BUSY + b"{\n}\n")
    with pytest.raises(LLMUnavailable, match="high demand"):
        stream(gemini)
    assert gemini.waits == []  # text was passed on already
    gemini = Gemini(BUSY, events('{"a": 1}'))  # nothing was, so it starts over
    assert stream(gemini)[1].data == {"a": 1}


def test_a_stream_that_just_ends_is_worth_trying_again() -> None:
    with pytest.raises(LLMUnavailable):
        stream(Gemini(events('{"a": 1}', reason=None)))


def test_a_blocked_prompt_is_not() -> None:
    blocked = b'data: {"promptFeedback": {"blockReason": "SAFETY"}}\r\n\r\n'
    with pytest.raises(LLMError) as error:
        stream(Gemini(blocked))
    assert not isinstance(error.value, LLMUnavailable)
