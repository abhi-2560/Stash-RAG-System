"use client";

import { createContext, use, useId, useMemo, useState } from "react";
import { flushSync } from "react-dom";
import ReactMarkdown, { type Components } from "react-markdown";
import type { Answer, Citation } from "@/lib/api";
import { citationMarkers, plainPassage } from "@/lib/citations";
import { cn } from "@/lib/utils";

/** The open source, and the marker that opened it if it was opened from the answer. */
type Selection = { marker: string; from?: HTMLElement };

/** The answer, with the passages it cites beside it (below it on small screens). */
export function AnswerView({ answer }: { answer: Answer }) {
  const id = useId();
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
      <p className="text-muted-foreground max-w-prose">
        {answer.answer} Try different words, or add a document that covers it.
      </p>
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
  // Answers are written by a model that has read untrusted documents, so links are shown
  // as plain text and images are dropped: either could send data to another site.
  a: ({ children }) => <>{children}</>,
};

function AnswerText({
  answer,
  selected,
  onSelect,
}: { answer: Answer } & Omit<Citing, "citations">) {
  const { citations } = answer;
  const plugins = useMemo(() => [citationMarkers(citations)], [citations]);
  return (
    <CitingContext value={{ citations, selected, onSelect }}>
      <div className="answer max-w-prose min-w-0 leading-relaxed break-words">
        <ReactMarkdown rehypePlugins={plugins} disallowedElements={["img"]} components={components}>
          {answer.answer}
        </ReactMarkdown>
      </div>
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

function Source({
  id,
  number,
  citation,
  open,
  onToggle,
  onBack,
}: {
  id: string;
  number: number;
  citation: Citation;
  open: boolean;
  onToggle: () => void;
  onBack?: () => void;
}) {
  return (
    <li
      id={id}
      className={cn(
        // The scroll margin keeps it clear of the question box at the bottom of the page.
        "bg-card relative scroll-mt-2 scroll-mb-32 rounded-lg border py-2.5 pr-3 pl-11 text-sm",
        open && "border-ring",
      )}
    >
      <span className="bg-highlight text-highlight-foreground absolute top-3 left-3 flex h-4.5 min-w-4.5 items-center justify-center rounded-sm px-1 text-xs font-semibold tabular-nums">
        {number}
      </span>
      <p className="font-medium break-words">
        {citation.docTitle}
        {citation.page && (
          <span className="text-muted-foreground font-normal"> · page {citation.page}</span>
        )}
      </p>
      <p
        className={cn(
          "text-muted-foreground mt-1 break-words whitespace-pre-line",
          open ? "max-h-80 overflow-y-auto" : "line-clamp-3",
        )}
        tabIndex={open ? 0 : undefined}
      >
        {plainPassage(citation.snippet)}
      </p>
      <button
        type="button"
        aria-expanded={open}
        onClick={onToggle}
        className="text-primary focus-visible:ring-ring mt-1.5 cursor-pointer rounded-sm font-medium outline-none hover:underline focus-visible:ring-2"
      >
        {open ? "Show less" : "Show passage"}
      </button>
      {onBack && (
        <button
          type="button"
          onClick={onBack}
          className="text-primary focus-visible:ring-ring mt-1.5 ml-4 cursor-pointer rounded-sm font-medium outline-none hover:underline focus-visible:ring-2"
        >
          Back to answer
        </button>
      )}
    </li>
  );
}
