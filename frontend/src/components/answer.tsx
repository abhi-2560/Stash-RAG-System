"use client";

import { SearchX } from "lucide-react";
import { createContext, use, useId, useMemo, useState } from "react";
import { flushSync } from "react-dom";
import type { Components } from "react-markdown";
import { Markdown } from "@/components/markdown";
import { ErrorText } from "@/components/states";
import type { Answer, Citation, Document } from "@/lib/api";
import { citationMarkers, plainPassage, repairTables } from "@/lib/citations";
import { isViewable, useOpenDocument } from "@/lib/open-document";
import { useCanEditDocuments } from "@/lib/queries";
import { cn } from "@/lib/utils";

/** The open source, and the marker that opened it if it was opened from the answer. */
type Selection = { marker: string; from?: HTMLElement };

/** What is shown of an answer. All there is while it is still being written. */
type Shown = Pick<Answer, "answer" | "answered" | "citations">;

/** The answer, with the passages it cites beside it (below it on small screens). */
export function AnswerView({
  slug,
  answer,
  documents,
}: {
  slug: string;
  answer: Shown;
  /** The organization's documents, once they are loaded. */
  documents?: Document[];
}) {
  const id = useId();
  const canEdit = useCanEditDocuments();
  const [selection, setSelection] = useState<Selection | null>(null);
  const selected = selection?.marker ?? null;

  function select(marker: string, from: HTMLElement) {
    // Open the passage first, so that scrolling takes its full height into account.
    flushSync(() => setSelection({ marker, from }));
    document.getElementById(`${id}-${marker}`)?.scrollIntoView({ block: "nearest" });
  }

  function backToAnswer(from: HTMLElement) {
    from.focus({ preventScroll: true });
    from.scrollIntoView({ block: "center" });
  }

  if (!answer.answered) {
    return (
      <div className="bg-card flex max-w-prose items-start gap-3 rounded-xl border p-4 shadow-xs">
        <SearchX aria-hidden className="text-muted-foreground mt-0.5 size-5 shrink-0" />
        <p className="text-muted-foreground min-w-0">
          {answer.answer}{" "}
          {canEdit
            ? "Try different words, or add a document that covers it."
            : "Try different words, or ask your org admin to add a document that covers it."}
        </p>
      </div>
    );
  }
  return (
    <div className="grid gap-x-10 gap-y-6 lg:grid-cols-[minmax(0,1fr)_22rem]">
      <AnswerText answer={answer} selected={selected} onSelect={select} />
      <section aria-label="Sources" className="min-w-0">
        <ol className="space-y-2">
          {answer.citations.map((citation, index) => (
            <Source
              key={citation.marker}
              slug={slug}
              document={documents?.find((document) => document.id === citation.documentId)}
              isDeleted={!!documents?.every((document) => document.id !== citation.documentId)}
              id={`${id}-${citation.marker}`}
              number={index + 1}
              citation={citation}
              open={selected === citation.marker}
              onToggle={() =>
                setSelection(selected === citation.marker ? null : { marker: citation.marker })
              }
              onBack={
                selected === citation.marker && selection?.from
                  ? () => backToAnswer(selection.from!)
                  : undefined
              }
            />
          ))}
        </ol>
      </section>
    </div>
  );
}

type Citing = {
  citations: Citation[];
  selected: string | null;
  onSelect: (marker: string, from: HTMLElement) => void;
};
const CitingContext = createContext<Citing>({ citations: [], selected: null, onSelect: () => {} });

// Defined once: a component created during rendering is a new one every time, so selecting a
// marker would replace its button and drop the keyboard focus on it.
const components: Components = {
  cite: ({ node }) => <Marker marker={String(node?.properties.dataMarker)} />,
};

function AnswerText({ answer, selected, onSelect }: { answer: Shown } & Omit<Citing, "citations">) {
  const { citations } = answer;
  const plugins = useMemo(() => [citationMarkers(citations)], [citations]);
  return (
    <CitingContext value={{ citations, selected, onSelect }}>
      <Markdown className="max-w-prose leading-7" rehypePlugins={plugins} components={components}>
        {answer.answer}
      </Markdown>
    </CitingContext>
  );
}

function Marker({ marker }: { marker: string }) {
  const { citations, selected, onSelect } = use(CitingContext);
  const index = citations.findIndex((citation) => citation.marker === marker);
  return (
    <button
      type="button"
      aria-label={`Source ${index + 1}: ${citations[index].docTitle}`}
      aria-pressed={selected === marker}
      onClick={(event) => onSelect(marker, event.currentTarget)}
      className={cn(
        "bg-highlight text-highlight-foreground focus-visible:ring-ring mx-0.5 inline-flex h-4.5 min-w-4.5 cursor-pointer items-center justify-center rounded-sm px-1 align-text-top text-xs font-semibold tabular-nums outline-none focus-visible:ring-2",
        selected === marker && "ring-foreground ring-2",
      )}
    >
      {index + 1}
    </button>
  );
}

const linkStyle =
  "text-primary focus-visible:ring-ring cursor-pointer rounded-sm font-medium outline-none hover:underline focus-visible:ring-2 disabled:pointer-events-none disabled:opacity-50";

function Source({
  slug,
  document,
  isDeleted,
  id,
  number,
  citation,
  open,
  onToggle,
  onBack,
}: {
  slug: string;
  document?: Document;
  isDeleted: boolean;
  id: string;
  number: number;
  citation: Citation;
  open: boolean;
  onToggle: () => void;
  onBack?: () => void;
}) {
  const original = useOpenDocument(slug);
  return (
    <li
      id={id}
      className={cn(
        // The scroll margin keeps it clear of the question box at the bottom of the page.
        "bg-card relative scroll-mt-2 scroll-mb-40 rounded-xl border py-3 pr-3.5 pl-11 text-sm shadow-xs transition-[border-color,box-shadow]",
        open && "border-ring shadow-sm",
      )}
    >
      <span className="bg-highlight text-highlight-foreground absolute top-3.5 left-3.5 flex h-4.5 min-w-4.5 items-center justify-center rounded-sm px-1 text-xs font-semibold tabular-nums">
        {number}
      </span>
      <p className="font-medium break-words">
        {citation.docTitle}
        {citation.page && (
          <span className="text-muted-foreground font-normal"> · page {citation.page}</span>
        )}
      </p>
      {open ? (
        <div className="text-muted-foreground mt-1 max-h-80 overflow-y-auto" tabIndex={0}>
          <Markdown>{repairTables(citation.snippet)}</Markdown>
        </div>
      ) : (
        <p className="text-muted-foreground mt-1 line-clamp-3 break-words whitespace-pre-line">
          {plainPassage(citation.snippet)}
        </p>
      )}
      <div className="mt-1.5 flex flex-wrap gap-x-4 gap-y-1">
        <button type="button" aria-expanded={open} onClick={onToggle} className={linkStyle}>
          {open ? "Show less" : "Show passage"}
        </button>
        {document && (
          <button
            type="button"
            disabled={original.isPending}
            onClick={() => original.open(document, citation.page)}
            className={linkStyle}
          >
            {isViewable(document) ? "Open document" : "Download document"}
          </button>
        )}
        {isDeleted && <span className="text-muted-foreground">This document has been deleted</span>}
        {onBack && (
          <button type="button" onClick={onBack} className={linkStyle}>
            Back to answer
          </button>
        )}
      </div>
      {original.error && <ErrorText error={original.error} />}
    </li>
  );
}
