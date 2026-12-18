"""Counts what each use of the model costs, so it can be saved whatever happens next."""

from collections.abc import Generator, Sequence
from dataclasses import dataclass
from typing import Any

from app.providers.llm import Generation, LLMClient, embed_batches

# The embedding API reports no token count. Measured on English text with
# gemini-embedding-001; other scripts, Hindi for one, use more tokens per character.
CHARS_PER_TOKEN = 4.2


def estimate_tokens(*texts: str) -> int:
    return round(sum(map(len, texts)) / CHARS_PER_TOKEN)


@dataclass
class Call:
    model: str
    tokens_in: int = 0
    tokens_out: int = 0
    estimated: bool = False


class MeteredLLM:
    """Passes calls on to a model client and keeps what each one used. drain() hands them
    over, to be saved by the caller."""

    def __init__(self, llm: LLMClient) -> None:
        self._llm = llm
        self._calls: list[Call] = []

    def drain(self) -> list[Call]:
        calls, self._calls = self._calls, []
        return calls

    def embed_query(self, model: str, text: str) -> list[float]:
        vector = self._llm.embed_query(model, text)
        self._calls.append(Call(model, estimate_tokens(text), estimated=True))
        return vector

    def embed_documents(self, model: str, texts: Sequence[str], *, title: str) -> list[list[float]]:
        vectors: list[list[float]] = []
        # A request at a time, so that those paid for are counted even if a later one fails.
        for batch in embed_batches(texts):
            vectors += self._llm.embed_documents(model, batch, title=title)
            self._calls.append(Call(model, estimate_tokens(*batch), estimated=True))
        return vectors

    def generate_json(
        self, model: str, *, system: str, prompt: str, schema: dict[str, Any]
    ) -> Generation:
        generation = self._llm.generate_json(model, system=system, prompt=prompt, schema=schema)
        self._calls.append(Call(model, generation.tokens_in, generation.tokens_out))
        return generation

    def stream_json(
        self, model: str, *, system: str, prompt: str, schema: dict[str, Any]
    ) -> Generator[str, None, Generation]:
        # Entered at the first piece and kept current, because a stream that is stopped or
        # breaks off is billed too, and never says for how much.
        call = None
        stream = self._llm.stream_json(model, system=system, prompt=prompt, schema=schema)
        while True:
            try:
                raw = next(stream)
            except StopIteration as done:
                if call is None:
                    call = Call(model)
                    self._calls.append(call)
                call.tokens_in, call.tokens_out = done.value.tokens_in, done.value.tokens_out
                call.estimated = False
                return done.value
            if call is None:
                call = Call(model, estimate_tokens(system, prompt), estimated=True)
                self._calls.append(call)
            call.tokens_out = estimate_tokens(raw)
            yield raw
