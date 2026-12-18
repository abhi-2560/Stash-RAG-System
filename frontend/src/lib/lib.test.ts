import type { Element, Root } from "hast";
import { describe as group, expect, test } from "vitest";
import { ApiError, describe, shouldRetry, unwrap, type Citation } from "./api";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { readLines } from "./ask";
import { citationMarkers, plainPassage, repairTables } from "./citations";
import {
  fileSize,
  monthName,
  recentMonths,
  usd,
  describeAudit,
  count,
  slugify,
  timeAgo,
  uploadProblem,
} from "./format";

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
  expect(plainPassage("| A | B |\n|---|:-:|\n| **1** | `x` |")).toBe("A · B\n1 · x");
  expect(plainPassage("*Note*: see [the guide](https://x.example)")).toBe("Note: see the guide");
  // Symbols that aren't formatting stay.
  for (const text of ["2 * 3 * 4", "a*b*c", "snake_case_name", "a || b", "__init__.py"]) {
    expect(plainPassage(text)).toBe(text);
  }
});

group("repairTables", () => {
  const divider = "|---|---|";
  test("leaves whole tables, text, and code alone", () => {
    for (const text of [
      `| A | B |\n${divider}\n| 1 | 2 |\n| 3 | 4 |`,
      "a | b\nplain text",
      "```\n| not | a table |\n```",
    ]) {
      expect(repairTables(text)).toBe(text);
    }
  });
  test("gives a table that lost its first rows an empty header", () => {
    expect(repairTables("| 1 | 2 |\n| 3 | 4 |")).toBe(`\n| | |\n${divider}\n| 1 | 2 |\n| 3 | 4 |`);
    expect(repairTables(`${divider}\n| 1 | 2 |`)).toBe(`\n| | |\n${divider}\n| 1 | 2 |`);
  });
});

test("count", () => {
  expect([count(1, "document"), count(2, "document")]).toEqual(["1 document", "2 documents"]);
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
  expect(describe(409, { detail: { code: "name_taken", message: "Taken." } })).toBe("Taken.");
  expect(describe(500, undefined)).toMatch(/Something went wrong/);
});

test("unwrap", async () => {
  const response = (status: number) => new Response(null, { status });
  expect(await unwrap(Promise.resolve({ data: 1, response: response(200) }))).toBe(1);
  await expect(
    unwrap(Promise.resolve({ error: { detail: "No" }, response: response(403) })),
  ).rejects.toMatchObject({ status: 403, message: "No" });
  await expect(
    unwrap(Promise.resolve({ error: { detail: { code: "x" } }, response: response(409) })),
  ).rejects.toMatchObject({ code: "x" });
  // An error response with an empty body must not pass as success.
  await expect(unwrap(Promise.resolve({ response: response(502) }))).rejects.toThrow(ApiError);
  await expect(unwrap(Promise.reject(new TypeError("x")))).rejects.toMatchObject({ status: 0 });
});

test("shouldRetry", () => {
  expect(shouldRetry(0, new ApiError(503, ""))).toBe(true);
  expect(shouldRetry(2, new ApiError(503, ""))).toBe(false);
  expect(shouldRetry(0, new ApiError(403, ""))).toBe(false);
});

group("describeAudit", () => {
  test.each([
    [
      "tenant.update",
      null,
      { status: { from: "active", to: "suspended" } },
      "Suspended the organization",
    ],
    [
      "tenant.update",
      null,
      { name: { from: "A", to: "B" } },
      "Renamed the organization from “A” to “B”",
    ],
    [
      "user.persona_change",
      "a@b.co",
      { from: "org_member", to: "org_admin" },
      "Changed a@b.co from member to org admin",
    ],
    ["invitation.create", "a@b.co", { persona: "org_member" }, "Invited a@b.co as member"],
    ["document.delete", "Leave policy", null, "Deleted the document “Leave policy”"],
    ["something.new", null, null, "something.new"],
  ])("%s", (action, target, details, sentence) => {
    expect(describeAudit({ action, target, details })).toBe(sentence);
  });
});

test("readLines survives lines and characters cut anywhere", async () => {
  const bytes = new TextEncoder().encode('{"a":"caf\u00e9"}\n\n{"a":"2"}\n{"unfinished');
  for (const size of [1, 2, 7, 1000]) {
    const stream = new ReadableStream<Uint8Array>({
      start(controller) {
        for (let i = 0; i < bytes.length; i += size) controller.enqueue(bytes.slice(i, i + size));
        controller.close();
      },
    });
    const lines = [];
    for await (const line of readLines(stream)) lines.push(line);
    expect(lines).toEqual([{ a: "caf\u00e9" }, { a: "2" }]);
  }
});

test.each([
  ["English", "**Monday to Saturday, 9:30 am to 6:00 pm.** [S1]\n\n- Be there by 9:30 [S2]"],
  ["Hindi", "**कंपनी के काम के दिन सोमवार से शनिवार हैं।** [S6]\n\n- सुबह 9:30 बजे तक [S2]"],
])("the bold lead of an answer is shown bold: %s", (_, answer) => {
  const html = renderToStaticMarkup(
    createElement(ReactMarkdown, { remarkPlugins: [[remarkGfm, { singleTilde: false }]] }, answer),
  );
  expect(html).toMatch(/^<p><strong>[^*]+<\/strong> \[S\d\]<\/p>/);
  expect(html).toContain("<li>");
  expect(html).not.toContain("**");
});

test("usage formats", () => {
  expect([usd(0), usd(0.0004), usd(1.239), usd(1234.5)]).toEqual([
    "$0.00",
    "<$0.01",
    "$1.24",
    "$1,234.50",
  ]);
  expect([fileSize(0), fileSize(1023), fileSize(1536), fileSize(25 * 1024 * 1024)]).toEqual([
    "0 B",
    "1023 B",
    "1.5 KB",
    "25 MB",
  ]);
  expect(recentMonths(3, new Date("2027-01-31T23:00:00Z"))).toEqual([
    "2027-01",
    "2026-12",
    "2026-11",
  ]);
  expect(monthName("2026-03")).toBe("March 2026");
});
