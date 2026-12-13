"use client";

import { useMutation } from "@tanstack/react-query";
import { ArrowUp } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { AnswerView } from "@/components/answer";
import { InlineError, LoadError, Message } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { unwrap, useApi, type Answer } from "@/lib/api";
import { useDocuments } from "@/lib/queries";

const MAX_QUESTION = 2000;

type Exchange = { id: number; question: string; answer?: Answer; error?: string };

export function Chat({ slug }: { slug: string }) {
  const api = useApi();
  const documents = useDocuments(slug);
  const [exchanges, setExchanges] = useState<Exchange[]>([]);
  const [draft, setDraft] = useState("");
  const latest = useRef<HTMLElement>(null);
  const count = exchanges.length;

  function update(id: number, change: Partial<Exchange>) {
    setExchanges((all) => all.map((e) => (e.id === id ? { ...e, ...change } : e)));
  }

  const ask = useMutation({
    mutationFn: ({ question }: { id: number; question: string }) =>
      unwrap(
        api.POST("/tenants/{tenant_slug}/query", {
          params: { path: { tenant_slug: slug } },
          body: { question },
        }),
      ),
    onSuccess: (answer, { id }) => update(id, { answer }),
    onError: (error, { id }) => update(id, { error: error.message }),
  });

  // Bring a new question to the top, leaving room below for its answer.
  useEffect(() => {
    if (count) latest.current?.scrollIntoView({ block: "start" });
  }, [count]);

  function submit(event?: FormEvent) {
    event?.preventDefault();
    const question = draft.trim();
    if (!question || ask.isPending) return;
    const id = count;
    setExchanges((all) => [...all, { id, question }]);
    setDraft("");
    ask.mutate({ id, question });
  }

  function retry({ id, question }: Exchange) {
    update(id, { error: undefined });
    ask.mutate({ id, question });
  }

  function onKeyDown(event: KeyboardEvent) {
    // isComposing: Enter also confirms a word when typing Japanese, Chinese, or Korean.
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      submit();
    }
  }

  if (documents.error && count === 0) {
    return <LoadError error={documents.error} retry={() => documents.refetch()} />;
  }

  return (
    <main className="mx-auto flex min-h-full max-w-6xl flex-col px-4">
      <div className="flex-1 pb-8">
        {count === 0 && documents.data && (
          <Welcome
            slug={slug}
            ready={documents.data.filter((d) => d.status === "ready").length}
            working={documents.data.some(
              (d) => d.status === "pending" || d.status === "processing",
            )}
          />
        )}
        {exchanges.map((exchange, index) => (
          <article
            key={exchange.id}
            ref={index === count - 1 ? latest : undefined}
            className="scroll-mt-2 border-b py-8 last:min-h-[60vh] last:border-0"
          >
            <h2 className="mb-4 max-w-prose text-lg font-semibold break-words whitespace-pre-wrap">
              {exchange.question}
            </h2>
            <div aria-live="polite">
              {exchange.answer ? (
                <AnswerView answer={exchange.answer} />
              ) : exchange.error ? (
                <div className="flex flex-wrap items-center gap-3">
                  <InlineError>{exchange.error}</InlineError>
                  <Button
                    variant="outline"
                    size="sm"
                    disabled={ask.isPending}
                    onClick={() => retry(exchange)}
                  >
                    Try again
                  </Button>
                </div>
              ) : (
                <div className="max-w-prose space-y-2.5">
                  <span className="sr-only">Searching your documents</span>
                  <Skeleton className="h-4 w-full" />
                  <Skeleton className="h-4 w-11/12" />
                  <Skeleton className="h-4 w-2/3" />
                </div>
              )}
            </div>
          </article>
        ))}
      </div>

      <form onSubmit={submit} className="bg-background sticky bottom-0 pb-4">
        <div className="bg-card border-input focus-within:border-ring focus-within:ring-ring/30 flex items-end gap-2 rounded-xl border p-2 focus-within:ring-3">
          <Textarea
            aria-label="Your question"
            placeholder="Ask a question about your documents"
            autoFocus
            rows={1}
            maxLength={MAX_QUESTION}
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            onKeyDown={onKeyDown}
            className="max-h-48 min-h-9 resize-none border-0 bg-transparent text-base shadow-none focus-visible:ring-0 dark:bg-transparent"
          />
          <Button
            type="submit"
            size="icon-lg"
            aria-label="Ask"
            disabled={!draft.trim() || ask.isPending}
          >
            <ArrowUp />
          </Button>
        </div>
        <p className="text-muted-foreground mt-2 text-center text-xs">
          Each question is answered on its own, so include what it&apos;s about.
        </p>
      </form>
    </main>
  );
}

function Welcome({ slug, ready, working }: { slug: string; ready: number; working: boolean }) {
  if (ready > 0) {
    return (
      <Message title="What would you like to know?">
        Answers come only from your {ready === 1 ? "document" : `${ready} documents`}, and every
        statement links to the passage it came from.
      </Message>
    );
  }
  return (
    <Message
      title={working ? "Your documents are being processed" : "Add a document to get started"}
      action={
        <Button asChild variant={working ? "outline" : "default"}>
          <Link href={`/t/${slug}/documents`}>{working ? "See progress" : "Go to documents"}</Link>
        </Button>
      }
    >
      {working
        ? "You can ask questions as soon as the first one is ready."
        : "Questions are answered only from documents you upload."}
    </Message>
  );
}
