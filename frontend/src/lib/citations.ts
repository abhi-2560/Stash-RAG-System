import type { Element, ElementContent, Root } from "hast";
import type { Citation } from "./api";

const MARKER = /\[(S\d+)\]/g;

/**
 * Rehype plugin: turns [S1] in an answer into <cite data-marker="S1">. Code is left alone,
 * as are markers without a matching citation. Spaces before a marker are dropped, so it
 * sits against the word it supports.
 */
export function citationMarkers(citations: Citation[]) {
  const known = new Set(citations.map((citation) => citation.marker));

  function split(text: string): ElementContent[] {
    const parts: ElementContent[] = [];
    let position = 0;
    for (const match of text.matchAll(MARKER)) {
      if (!known.has(match[1])) continue;
      const before = text.slice(position, match.index).replace(/\s+$/, "");
      if (before) parts.push({ type: "text", value: before });
      parts.push({
        type: "element",
        tagName: "cite",
        properties: { dataMarker: match[1] },
        children: [],
      });
      position = match.index + match[0].length;
    }
    const rest = text.slice(position);
    if (rest) parts.push({ type: "text", value: rest });
    return parts;
  }

  function visit(node: Root | Element): void {
    node.children = node.children.flatMap((child): ElementContent[] => {
      if (child.type === "text") return split(child.value);
      if (child.type === "element" && child.tagName !== "code") visit(child);
      return [child as ElementContent];
    });
  }

  return () => (tree: Root) => visit(tree);
}

const TABLE_ROW = /^\s*\|.*\|\s*$/;
const TABLE_DIVIDER = /^\s*\|(\s*:?-+:?\s*\|)+\s*$/;

/** A few lines of a passage as plain text. Passages are Markdown source. */
export function plainPassage(text: string): string {
  return text
    .split("\n")
    .filter((line) => !TABLE_DIVIDER.test(line))
    .map((line) =>
      TABLE_ROW.test(line)
        ? line
            .trim()
            .slice(1, -1)
            .split("|")
            .map((cell) => cell.trim())
            .filter(Boolean)
            .join(" · ")
        : line,
    )
    .join("\n")
    .replace(/^#{1,6} +/gm, "")
    .replace(/!?\[([^\]\n]*)\]\([^)\n]*\)/g, "$1")
    .replace(/(?<!\w)\*\*(?=\S)(.+?)\*\*/g, "$1")
    .replace(/(?<![\w*])\*(?=\S)([^*\n]+)\*(?![\w*])/g, "$1")
    .replace(/`([^`\n]+)`/g, "$1")
    .replace(/\n\s*\n/g, "\n")
    .trim();
}

/**
 * A passage is cut out of a document, so a table may have lost its first rows. Without a
 * header, Markdown shows it as lines of pipes, so this gives it an empty one.
 */
export function repairTables(text: string): string {
  const result: string[] = [];
  let inTable = false;
  let inCode = false;
  const lines = text.split("\n");
  lines.forEach((line, index) => {
    if (/^\s*(```|~~~)/.test(line)) inCode = !inCode;
    const isRow = !inCode && TABLE_ROW.test(line);
    if (isRow && !inTable && !TABLE_DIVIDER.test(lines[index + 1] ?? "")) {
      const columns = line.trim().split(/(?<!\\)\|/).length - 2;
      result.push("", `|${" |".repeat(columns)}`);
      if (!TABLE_DIVIDER.test(line)) result.push(`|${"---|".repeat(columns)}`);
    }
    inTable = isRow;
    result.push(line);
  });
  return result.join("\n");
}
