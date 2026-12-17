import type { Client } from "openapi-fetch";
import { ApiError, unwrap, type Answer, type Citation } from "./api";
import type { components, paths } from "./api-schema";

/** An answer that is still being written. Each piece ends in a citation, and nothing shown
 * is taken back. */
export type Partial = { searchQuery: string | null; answer: string; citations: Citation[] };

type Schemas = components["schemas"];
type Event =
  | { type: "search"; searchQuery: string | null }
  | { type: "text"; text: string; citations: Citation[] }
  | { type: "done"; answer: Answer }
  | { type: "error"; status: number; detail: string };

/** One JSON value per line, however the network happened to cut them. */
export async function* readLines<T>(stream: ReadableStream<Uint8Array>): AsyncGenerator<T> {
  const reader = stream.getReader();
  const decoder = new TextDecoder();
  let rest = "";
  for (;;) {
    const { done, value } = await reader.read();
    rest += decoder.decode(value, { stream: !done });
    const lines = rest.split("\n");
    rest = lines.pop()!;
    for (const line of lines) if (line) yield JSON.parse(line) as T;
    if (done) return;
  }
}

/** Asks a question. onProgress is called as the answer grows; the returned one is complete. */
export async function ask(
  api: Client<paths>,
  slug: string,
  body: Schemas["QueryIn"],
  signal: AbortSignal,
  onProgress: (partial: Partial) => void,
): Promise<Answer> {
  const stream = (await unwrap(
    api.POST("/tenants/{tenant_slug}/query/stream", {
      params: { path: { tenant_slug: slug } },
      body,
      signal,
      parseAs: "stream",
    }),
  )) as ReadableStream<Uint8Array>;

  let partial: Partial = { searchQuery: null, answer: "", citations: [] };
  const lost = "The connection was lost before the answer was finished. Try again.";
  try {
    for await (const event of readLines<Event>(stream)) {
      if (event.type === "done") return event.answer;
      if (event.type === "error") throw new ApiError(event.status, event.detail);
      partial =
        event.type === "search"
          ? { ...partial, searchQuery: event.searchQuery }
          : {
              ...partial,
              answer: partial.answer + event.text,
              citations: [...partial.citations, ...event.citations],
            };
      onProgress(partial);
    }
  } catch (error) {
    throw error instanceof ApiError ? error : new ApiError(0, lost);
  }
  throw new ApiError(0, lost);
}
