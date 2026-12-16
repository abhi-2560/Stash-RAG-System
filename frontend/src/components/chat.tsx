"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ArrowUp, Square } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import {
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
  type ReactNode,
} from "react";
import { AnswerView } from "@/components/answer";
import { PageHeader } from "@/components/page";
import { OrgTabs } from "@/components/shell";
import { ErrorText, InlineError, Loading, LoadError, Message } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { unwrap, useApi, type Answer } from "@/lib/api";
import { count, timeAgo } from "@/lib/format";
import {
  isWorking,
  keys,
  useCanEditDocuments,
  useDocuments,
  useHistory,
  useMe,
} from "@/lib/queries";

const MAX_QUESTION = 2000;

type Exchange = {
  key: string;
  question: string;
  askedAt?: string; // earlier questions only
  answer?: Answer;
  error?: Error;
  stopped?: boolean;
};

export function Chat({ slug }: { slug: string }) {
  const api = useApi();
  const queries = useQueryClient();
  const documents = useDocuments(slug);
  const canEdit = useCanEditDocuments();
  const history = useHistory(slug);
  const [asked, setAsked] = useState<Exchange[]>([]); // since the page was opened
  const [draft, setDraft] = useState("");
  const isMember = useMe().data?.persona === "org_member";

  // A question started on the home page arrives in the address. It moves into the box, to
  // be reviewed and sent from here.
  const router = useRouter();
  const handedOver = useSearchParams().get("q");
  const [taken, setTaken] = useState<string | null>(null);
  if (handedOver !== taken) {
    setTaken(handedOver);
    if (handedOver) setDraft(handedOver.slice(0, MAX_QUESTION));
  }
  useEffect(() => {
    if (handedOver) router.replace(`/t/${slug}/chat`);
  }, [handedOver, router, slug]);
  const main = useRef<HTMLElement>(null);
  const latest = useRef<HTMLElement>(null);
  const running = useRef<AbortController>(null);

  // Once outdated, the history also contains questions from this visit.
  const answeredHere = new Set(asked.map((exchange) => exchange.answer?.id));
  const earlier: Exchange[] = (history.data?.pages.flat() ?? [])
    .filter((past) => !answeredHere.has(past.id))
    .map((past) => ({
      key: past.id,
      question: past.question,
      askedAt: past.createdAt,
      answer: past,
    }))
    .reverse();
  const exchanges = [...earlier, ...asked];
  const newest = exchanges.at(-1)?.key;

  const ready = documents.data?.filter((d) => d.status === "ready").length ?? 0;
  const working = documents.data?.filter(isWorking).length ?? 0;
  const nothingToSearch = !!documents.data && ready === 0;

  function update(key: string, change: Partial<Exchange>) {
    setAsked((all) => all.map((e) => (e.key === key ? { ...e, ...change } : e)));
  }

  const ask = useMutation({
    mutationFn: ({ question, signal }: { key: string; question: string; signal: AbortSignal }) =>
      unwrap(
        api.POST("/tenants/{tenant_slug}/query", {
          params: { path: { tenant_slug: slug } },
          body: { question },
          signal,
        }),
      ),
    onSuccess: (answer, { key }) => {
      update(key, { answer });
      // Only marks it: the answer is on the page already.
      void queries.invalidateQueries({ queryKey: keys.history(slug), refetchType: "none" });
    },
    onError: (error, { key, signal }) =>
      update(key, signal.aborted ? { stopped: true } : { error }),
  });

  function start(key: string, question: string) {
    running.current = new AbortController();
    ask.mutate({ key, question, signal: running.current.signal });
  }

  // Bring the newest question to the top, leaving room below for its answer. Coming back to
  // this page runs effects again, which must not move it.
  const shown = useRef<string>(undefined);
  useEffect(() => {
    if (!newest || shown.current === newest) return;
    shown.current = newest;
    latest.current?.scrollIntoView({ block: "start" });
  }, [newest]);

  // Earlier questions are added above. Keep what was visible where it was.
  const before = useRef<number>(null);
  useLayoutEffect(() => {
    const area = main.current?.parentElement;
    if (!area || before.current === null) return;
    area.scrollTop += area.scrollHeight - before.current;
    before.current = null;
  }, [earlier.length]);

  function showEarlier() {
    before.current = main.current?.parentElement?.scrollHeight ?? null;
    void history.fetchNextPage().then(({ isError }) => {
      if (isError) before.current = null;
    });
  }

  function submit(event?: FormEvent) {
    event?.preventDefault();
    const question = draft.trim();
    if (!question || ask.isPending || nothingToSearch) return;
    const key = `asked-${asked.length}`;
    setAsked((all) => [...all, { key, question }]);
    setDraft("");
    start(key, question);
  }

  function retry({ key, question }: Exchange) {
    update(key, { error: undefined, stopped: undefined });
    start(key, question);
  }

  function onKeyDown(event: KeyboardEvent) {
    // isComposing: Enter also confirms a word when typing Japanese, Chinese, or Korean.
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      submit();
    }
  }

  if (documents.error && !documents.data && asked.length === 0) {
    return <LoadError error={documents.error} retry={() => documents.refetch()} />;
  }

  return (
    <main
      ref={main}
      aria-busy={history.isPending}
      className="mx-auto flex min-h-full max-w-5xl flex-col px-4 sm:px-8"
    >
      <div className="flex-1 pb-8">
        <div className="-mx-4 sm:-mx-8">
          <OrgTabs slug={slug} />
        </div>
        <div className="pt-8">
          <PageHeader
            title="Ask"
            description="Answers come only from the documents, with links to the passages they came from."
          />
        </div>
        {history.error && (
          <div className="flex flex-wrap items-center gap-3 pt-8">
            <InlineError>Your earlier questions could not be loaded.</InlineError>
            <Button variant="outline" size="sm" onClick={() => history.refetch()}>
              Load them again
            </Button>
          </div>
        )}
        {history.hasNextPage && (
          <div className="pt-6 text-center">
            <Button
              variant="outline"
              size="sm"
              disabled={history.isFetchingNextPage}
              onClick={showEarlier}
            >
              Show earlier questions
            </Button>
          </div>
        )}
        {exchanges.length === 0 &&
          (documents.isPending || history.isPending ? (
            <Loading />
          ) : (
            <Welcome slug={slug} ready={ready} working={working > 0} canEdit={canEdit} />
          ))}
        {exchanges.map((exchange, index) => (
          <article
            key={exchange.key}
            ref={index === exchanges.length - 1 ? latest : undefined}
            className="scroll-mt-2 border-b py-8 last:min-h-[60vh] last:border-0"
          >
            <div className="mb-4">
              <h2 className="max-w-prose text-lg font-semibold break-words whitespace-pre-wrap">
                {exchange.question}
              </h2>
              {exchange.askedAt && (
                <p className="text-muted-foreground mt-0.5 text-sm">{timeAgo(exchange.askedAt)}</p>
              )}
            </div>
            <div aria-live="polite">
              {exchange.answer ? (
                <AnswerView slug={slug} answer={exchange.answer} documents={documents.data} />
              ) : exchange.error || exchange.stopped ? (
                <div className="flex flex-wrap items-center gap-3">
                  {exchange.error ? (
                    <ErrorText error={exchange.error} />
                  ) : (
                    <p className="text-muted-foreground text-sm">You stopped this question.</p>
                  )}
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
            aria-describedby="question-hint"
            placeholder="Ask a question about your documents"
            autoFocus
            rows={1}
            maxLength={MAX_QUESTION}
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            onKeyDown={onKeyDown}
            className="max-h-48 min-h-9 resize-none border-0 bg-transparent text-base shadow-none focus-visible:ring-0 dark:bg-transparent"
          />
          {ask.isPending ? (
            <Button
              key="stop" // a new button, so a double click on Ask doesn't also stop it
              type="button"
              size="icon-lg"
              variant="outline"
              aria-label="Stop"
              onClick={() => running.current?.abort()}
            >
              <Square className="fill-current" />
            </Button>
          ) : (
            <Button
              key="ask"
              type="submit"
              size="icon-lg"
              aria-label="Ask"
              disabled={!draft.trim() || nothingToSearch}
            >
              <ArrowUp />
            </Button>
          )}
        </div>
        <p id="question-hint" className="text-muted-foreground mt-2 text-center text-xs">
          <Hint slug={slug} nothingToSearch={nothingToSearch} working={working} canEdit={canEdit} />
          {isMember && " Your organization's admins can see your questions, with your name."}
        </p>
      </form>
    </main>
  );
}

function Hint({
  slug,
  nothingToSearch,
  working,
  canEdit,
}: {
  slug: string;
  nothingToSearch: boolean;
  working: number;
  canEdit: boolean;
}): ReactNode {
  if (nothingToSearch && working === 0 && !canEdit) {
    return "There is nothing to search yet. Your org admins add the documents.";
  }
  if (nothingToSearch && working === 0) {
    return (
      <>
        There is nothing to search yet.{" "}
        <Link href={`/t/${slug}/documents`} className="text-primary font-medium hover:underline">
          Add a document
        </Link>{" "}
        before you ask.
      </>
    );
  }
  if (nothingToSearch) return "You can ask as soon as the first document is ready.";
  if (working > 0) {
    return `${count(working, "document")} still being processed. Answers don't include ${working === 1 ? "it" : "them"} yet.`;
  }
  return "Each question is answered on its own, so include what it's about.";
}

function Welcome({
  slug,
  ready,
  working,
  canEdit,
}: {
  slug: string;
  ready: number;
  working: boolean;
  canEdit: boolean;
}) {
  if (ready > 0) {
    return (
      <Message title="What would you like to know?">
        Answers come only from your {ready === 1 ? "document" : `${ready} documents`}, and every
        statement links to the passage it came from.
      </Message>
    );
  }
  if (!canEdit && !working) {
    return (
      <Message title="No documents yet">
        Your org admins add the documents that questions are answered from. You can ask as soon as
        the first one is ready.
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
