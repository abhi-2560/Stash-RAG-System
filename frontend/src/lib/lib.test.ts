import type { Element, Root } from "hast";
import { describe as group, expect, test } from "vitest";
import { ApiError, describe, shouldRetry, unwrap, type Citation } from "./api";
import { citationMarkers, plainPassage } from "./citations";
import { slugify, timeAgo, uploadProblem } from "./format";

function cite(marker: string): Citation {
  return { marker, documentId: "d", docTitle: "t", page: null, snippet: "s" };
}

function render(tree: Root | Element): string {
  return tree.children
    .map((node) => {
      if (node.type === "text") return node.value;
      if (node.type !== "element") return "";
      if (node.tagName === "cite") return `<${node.properties.dataMarker}>`;
      return `(${node.tagName} ${render(node)})`;
    })
    .join("");
}

function mark(children: Root["children"]): string {
  const tree: Root = { type: "root", children };
  citationMarkers([cite("S1"), cite("S12")])()(tree);
  return render(tree);
}

const text = (value: string) => ({ type: "text" as const, value });
const element = (tagName: string, value: string): Element => ({
  type: "element",
  tagName,
  properties: {},
  children: [text(value)],
});

group("citationMarkers", () => {
  test("replaces markers and closes the gap before them", () => {
    expect(mark([element("p", "35 days [S1]. Then [S1][S12] more")])).toBe(
      "(p 35 days<S1>. Then<S1><S12> more)",
    );
  });
  test("leaves unknown markers, plain brackets, and code alone", () => {
    expect(mark([text("a [S9] b[1] "), element("code", "x[S1]")])).toBe("a [S9] b[1] (code x[S1])");
  });
});

test("plainPassage", () => {
  expect(plainPassage("## Title\n\nText #1\n \n  - item\n")).toBe("Title\nText #1\n  - item");
});

test("timeAgo", () => {
  const now = Date.parse("2026-12-14T12:00:00Z");
  expect(timeAgo("2026-12-14T11:59:30Z", now)).toBe("just now");
  expect(timeAgo("2026-12-14T11:55:00Z", now)).toBe("5 minutes ago");
  expect(timeAgo("2026-12-13T11:00:00Z", now)).toBe("yesterday");
  expect(timeAgo("2026-11-01T12:00:00Z", now)).toBe("Nov 1, 2026");
});

test.each([
  ["Acme Corp.", "acme-corp"],
  ["  Café & Söhne  ", "cafe-sohne"],
  ["日本", ""],
  ["x".repeat(62) + " y", "x".repeat(62)],
])("slugify %s", (name, slug) => expect(slugify(name)).toBe(slug));

test("uploadProblem", () => {
  expect(uploadProblem({ name: "Guide.PDF", size: 10 })).toBeNull();
  expect(uploadProblem({ name: "run.exe", size: 10 })).toMatch(/Only PDF/);
  expect(uploadProblem({ name: "a.md", size: 0 })).toMatch(/empty/);
  expect(uploadProblem({ name: "a.md", size: 26 * 1024 * 1024 })).toMatch(/25 MB/);
});

test("describe turns API errors into sentences", () => {
  expect(describe(409, { detail: "Already uploaded." })).toBe("Already uploaded.");
  expect(describe(422, { detail: [{ msg: "Too long" }] })).toBe("Too long");
  expect(describe(500, undefined)).toMatch(/Something went wrong/);
});

test("unwrap", async () => {
  const response = (status: number) => new Response(null, { status });
  expect(await unwrap(Promise.resolve({ data: 1, response: response(200) }))).toBe(1);
  await expect(
    unwrap(Promise.resolve({ error: { detail: "No" }, response: response(403) })),
  ).rejects.toMatchObject({ status: 403, message: "No" });
  // An error response with an empty body must not pass as success.
  await expect(unwrap(Promise.resolve({ response: response(502) }))).rejects.toThrow(ApiError);
  await expect(unwrap(Promise.reject(new TypeError("x")))).rejects.toMatchObject({ status: 0 });
});

test("shouldRetry", () => {
  expect(shouldRetry(0, new ApiError(503, ""))).toBe(true);
  expect(shouldRetry(2, new ApiError(503, ""))).toBe(false);
  expect(shouldRetry(0, new ApiError(403, ""))).toBe(false);
});
