"""Stands in for the Gemini API in browser and load tests, so they are free, fast, and give
the same result every time.

Embeddings are made from the words of a text, so texts that share words are close. Answers
quote the sentence that shares the most words with the question, or refuse if none shares
enough. A question with the word "everything" gets every sentence of the best source.

    uv run uvicorn --app-dir tests fake_gemini:app --port 8190

FAKE_GEMINI_TOKENS_PER_MINUTE   embedding limit, enforced like Google's (default: none)
FAKE_GEMINI_SECONDS             how long each answer takes (default: 0)
"""

import asyncio
import hashlib
import json
import math
import os
import re
import time
from collections.abc import AsyncGenerator
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

from app.db.models import EMBEDDING_DIMENSIONS

TOKENS_PER_MINUTE = int(os.environ.get("FAKE_GEMINI_TOKENS_PER_MINUTE", 0))
ANSWER_SECONDS = float(os.environ.get("FAKE_GEMINI_SECONDS", 0))
CHARS_PER_TOKEN = 4.2  # measured on English text with the real gemini-embedding-001
STOP_WORDS = set("a an and are as at be by do does for how i in is it of on or the to what "
                 "when where which who why with you your".split())  # fmt: skip

app = FastAPI()
spent: list[tuple[float, float]] = []  # (time, tokens) of accepted embedding requests
stats = {"embed_requests": 0, "embed_rejected": 0, "embed_tokens": 0.0, "answers": 0}


def words(text: str) -> list[str]:
    return re.findall(r"\w+", text.lower())


def embed(text: str) -> list[float]:
    """Each word adds +1 or -1 in 16 places, so different words rarely look alike. Words with
    digits count more, as names and codes say more about a text than common words do."""
    vector = [0.001] * EMBEDDING_DIMENSIONS
    for word in set(words(text)) - STOP_WORDS:
        weight = 4 if re.search(r"\d", word) else 1
        digest = hashlib.sha512(word.encode()).digest()
        for i in range(0, 32, 2):
            place = int.from_bytes(digest[i : i + 2])
            sign = 1 if digest[32 + i // 2] % 2 else -1
            vector[place % EMBEDDING_DIMENSIONS] += sign * weight
    length = math.sqrt(sum(x * x for x in vector))
    return [x / length for x in vector]


@app.get("/stats")
def get_stats() -> dict[str, float]:
    return stats


@app.post("/v1beta/models/{call}")
async def model(call: str, request: Request) -> Any:
    body = await request.json()
    if call.endswith(":batchEmbedContents"):
        return embed_batch(body)
    stats["answers"] += 1
    await asyncio.sleep(ANSWER_SECONDS)
    reply = generate(body)
    if call.endswith(":streamGenerateContent"):
        return StreamingResponse(stream(reply), media_type="text/event-stream")
    return reply


async def stream(reply: dict[str, Any]) -> AsyncGenerator[str]:
    """The same reply in pieces, each ending after a citation, with pauses between them."""
    text = reply["candidates"][0]["content"]["parts"][0]["text"]
    pieces = [piece for piece in re.split(r"(?<=\[S\d\])", text) if piece]
    for number, piece in enumerate(pieces):
        if 0 < number < len(pieces) - 1:
            await asyncio.sleep(1.5)
        part = {"candidates": [{"content": {"parts": [{"text": piece}]}}]}
        yield f"data: {json.dumps(part)}\r\n\r\n"
    end = {"candidates": [{"finishReason": "STOP"}], "usageMetadata": reply["usageMetadata"]}
    yield f"data: {json.dumps(end)}\r\n\r\n"


def embed_batch(body: dict[str, Any]) -> Any:
    texts = [request["content"]["parts"][0]["text"] for request in body["requests"]]
    tokens = sum(map(len, texts)) / CHARS_PER_TOKEN
    now = time.monotonic()
    stats["embed_requests"] += 1
    if TOKENS_PER_MINUTE:
        spent[:] = [(at, n) for at, n in spent if now - at < 60]
        if sum(n for _, n in spent) + tokens > TOKENS_PER_MINUTE:
            stats["embed_rejected"] += 1
            wait = 60 - (now - spent[0][0]) if spent else 60
            return JSONResponse(quota_error(wait), status_code=429)
        spent.append((now, tokens))
    stats["embed_tokens"] += tokens
    return {"embeddings": [{"values": embed(text)} for text in texts]}


def quota_error(wait: float) -> dict[str, Any]:
    return {
        "error": {
            "message": f"You exceeded your quota.\n* Quota exceeded, limit: {TOKENS_PER_MINUTE}",
            "details": [
                {"violations": [{"quotaId": "EmbedContentInputTokensPerMinute-FreeTier"}]},
                {"retryDelay": f"{wait:.3f}s"},
            ],
        }
    }


def rewrite(prompt: str) -> dict[str, Any]:
    """A message starting with "And" follows on from the question before it. Anything else
    stands on its own."""
    message = prompt.rsplit("Latest message: ", 1)[1]
    previous = re.findall(r"^User: (.*)$", prompt, re.MULTILINE)[-1]
    if message.lower().startswith("and "):
        message = f"{previous} {message[4:]}"
    return {
        "candidates": [
            {
                "content": {"parts": [{"text": json.dumps({"question": message})}]},
                "finishReason": "STOP",
            }
        ],
        "usageMetadata": {"promptTokenCount": len(prompt) // 4, "candidatesTokenCount": 10},
    }


def generate(body: dict[str, Any]) -> dict[str, Any]:
    prompt = body["contents"][0]["parts"][0]["text"]
    if "question" in body["generationConfig"]["responseJsonSchema"]["properties"]:
        return rewrite(prompt)
    question = set(words(prompt.rsplit("Question: ", 1)[1])) - STOP_WORDS
    sources = re.findall(r"\[(S\d+)\][^\n]*\n<source>\n(.*?)\n</source>", prompt, re.DOTALL)
    best = max(
        (
            (len(question & set(words(sentence))), -rank, sentence.strip(" #"), marker)
            for rank, (marker, text) in enumerate(sources)
            for sentence in re.split(r"(?<=[.!?])\s+|\n+", text)
        ),
        default=(0, 0, "", ""),
    )
    if "everything" in question and best[0]:
        # All sentences of the best source, to have an answer that takes a while.
        source = dict(sources)[best[3]]
        facts = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", source) if s.strip()[-1:] == "."]
        reply = {"answerable": True, "answer": " ".join(f"{f} [{best[3]}]" for f in facts)}
    elif best[0] * 2 >= len(question) > 0:
        reply = {"answerable": True, "answer": f"{best[2]} [{best[3]}]"}
    else:
        reply = {"answerable": False, "answer": ""}
    return {
        "candidates": [
            {"content": {"parts": [{"text": json.dumps(reply)}]}, "finishReason": "STOP"}
        ],
        "usageMetadata": {"promptTokenCount": len(prompt) // 4, "candidatesTokenCount": 20},
    }
