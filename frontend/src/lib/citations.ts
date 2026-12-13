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

/** Passages are Markdown source. Drop heading marks and blank lines, which only take space. */
export function plainPassage(text: string): string {
  return text
    .replace(/^#{1,6} +/gm, "")
    .replace(/\n\s*\n/g, "\n")
    .trim();
}
