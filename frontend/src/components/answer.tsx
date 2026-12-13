"use client";

import { useId, useMemo, useState } from "react";
import ReactMarkdown, { type Components } from "react-markdown";
import type { Answer, Citation } from "@/lib/api";
import { citationMarkers, plainPassage } from "@/lib/citations";
import { cn } from "@/lib/utils";

/** The answer, with the passages it cites beside it (below it on small screens). */
export function AnswerView({ answer }: { answer: Answer }) {
  const id = useId();
  const [selected, setSelected] = useState<string | null>(null);

  function select(marker: string) {
    setSelected(marker);
    document.getElementById(`${id}-${marker}`)?.scrollIntoView({ block: "nearest" });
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
      <section aria-label="Sources">
        <ol className="space-y-2">
          {answer.citations.map((citation, index) => (
            <Source
              key={citation.marker}
              id={`${id}-${citation.marker}`}
              number={index + 1}
              citation={citation}
              open={selected === citation.marker}
              onToggle={() => setSelected(selected === citation.marker ? null : citation.marker)}
            />
          ))}
        </ol>
      </section>
    </div>
  );
}

function AnswerText({
  answer,
  selected,
  onSelect,
}: {
  answer: Answer;
  selected: string | null;
  onSelect: (marker: string) => void;
}) {
  const { citations } = answer;
  const plugins = useMemo(() => [citationMarkers(citations)], [citations]);

  const components: Components = {
    cite: ({ node }) => {
      const marker = String(node?.properties.dataMarker);
      const index = citations.findIndex((citation) => citation.marker === marker);
      return (
        <button
          type="button"
          aria-label={`Source ${index + 1}: ${citations[index].docTitle}`}
          aria-pressed={selected === marker}
          onClick={() => onSelect(marker)}
          className={cn(
            "bg-highlight text-highlight-foreground focus-visible:ring-ring mx-0.5 inline-flex h-4.5 min-w-4.5 cursor-pointer items-center justify-center rounded-sm px-1 align-text-top text-xs font-semibold tabular-nums outline-none focus-visible:ring-2",
            selected === marker && "ring-foreground ring-2",
          )}
        >
          {index + 1}
        </button>
      );
    },
    // Answers are written by a model that has read untrusted documents, so links are shown
    // as plain text and images are dropped: either could send data to another site.
    a: ({ children }) => <>{children}</>,
  };

  return (
    <div className="answer max-w-prose min-w-0 leading-relaxed break-words">
      <ReactMarkdown rehypePlugins={plugins} disallowedElements={["img"]} components={components}>
        {answer.answer}
      </ReactMarkdown>
    </div>
  );
}

function Source({
  id,
  number,
  citation,
  open,
  onToggle,
}: {
  id: string;
  number: number;
  citation: Citation;
  open: boolean;
  onToggle: () => void;
}) {
  return (
    <li
      id={id}
      className={cn(
        "bg-card relative rounded-lg border py-2.5 pr-3 pl-11 text-sm",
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
    </li>
  );
}
