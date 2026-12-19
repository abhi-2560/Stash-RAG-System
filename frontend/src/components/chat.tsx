"use client";

import { useMutation, useQueryClient, type InfiniteData } from "@tanstack/react-query";
import {
  ArrowUp,
  FileText,
  FileUp,
  LoaderCircle,
  MessageSquare,
  Search,
  Square,
} from "lucide-react";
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
import { ChatMenu, ChatSidebar, ChatTitle } from "@/components/chat-list";
import { Feedback } from "@/components/feedback";
import { PageHeader } from "@/components/page";
import { OrgTabs } from "@/components/shell";
import { ErrorText, InlineError, Loading, LoadError, Message } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Textarea } from "@/components/ui/textarea";
import { useApi, type Answer, type PastAnswer } from "@/lib/api";
import { ask as askStreaming, type Partial as PartialAnswer } from "@/lib/ask";
import { count, timeAgo } from "@/lib/format";
import {
  isWorking,
  keys,
  useCanEditDocuments,
  useConversations,
  useConversationsQuery,
  useDocuments,
  useHistory,
  useMe,
} from "@/lib/queries";

const MAX_QUESTION = 2000;

type Exchange = {
  key: string;
  chat: string;
  question: string;
  askedAt?: string; // earlier questions only
  partial?: PartialAnswer; // while it is being written
  answer?: Answer;
  error?: Error;
  stopped?: boolean;
};

export function Chat({ slug }: { slug: string }) {
  const api = useApi();
  const queries = useQueryClient();
  const documents = useDocuments(slug);
  const canEdit = useCanEditDocuments();
  const conversations = useConversations(slug);
  const conversationsQuery = useConversationsQuery(slug);
  const sending = useRef(false);
  // Which chat is open: undefined until the person picks one (the latest is shown), and null
  // for a new chat that has no questions yet.
  const [picked, setPicked] = useState<string | null | undefined>(undefined);
  const searchParams = useSearchParams();
  const linked = searchParams.get("c");
  const [seenLink, setSeenLink] = useState<string | null>(null);
  if (linked !== seenLink) {
    setSeenLink(linked);
    if (linked) setPicked(linked);
  }
  const activeId = picked !== undefined ? picked : (conversations.data?.[0]?.id ?? null);
  const history = useHistory(slug, activeId);
  const loading = conversations.isPending || history.isLoading;
  const [asked, setAsked] = useState<Exchange[]>([]); // since the page was opened

  function open(id: string | null) {
    setPicked(id);
    // In the address, so a reload comes back to the same chat.
    window.history.replaceState(null, "", id ? `?c=${id}` : window.location.pathname);
  }
  const [draft, setDraft] = useState("");
  const isMember = useMe().data?.persona === "org_member";

  // A question started on the home page arrives in the address. It moves into the box, to
  // be reviewed and sent from here.
  const router = useRouter();
  const handedOver = searchParams.get("q");
  const [taken, setTaken] = useState<string | null>(null);
  if (handedOver !== taken) {
    setTaken(handedOver);
    if (handedOver) {
      setDraft(handedOver.slice(0, MAX_QUESTION));
      setPicked(null); // a question from the home page starts a new chat
    }
  }
  useEffect(() => {
    if (handedOver) router.replace(`/t/${slug}/chat`);
  }, [handedOver, router, slug]);
  const main = useRef<HTMLElement>(null);
  const box = useRef<HTMLTextAreaElement>(null);
  // The box can be typed in before React has loaded. Without this, what was typed by then
  // is erased by the next render.
  useLayoutEffect(() => {
    const typed = box.current?.value;
    if (typed) setDraft(typed.slice(0, MAX_QUESTION));
  }, []);
  // Ready to type on a computer. On a phone this would open the keyboard over the page.
  useEffect(() => {
    const idle = !document.activeElement || document.activeElement === document.body;
    if (idle && window.matchMedia("(pointer: fine)").matches) box.current?.focus();
  }, []);
  const latest = useRef<HTMLElement>(null);
  const running = useRef<AbortController>(null);

  // Once outdated, the history also contains questions from this visit.
  const answeredHere = new Set(asked.map((exchange) => exchange.answer?.id));
  const earlier: Exchange[] = (history.data?.pages.flat() ?? [])
    .filter((past) => !answeredHere.has(past.id))
    .map((past) => ({
      key: past.id,
      chat: past.conversationId,
      question: past.question,
      askedAt: past.createdAt,
      answer: past,
    }))
    .reverse();
  const exchanges = [...earlier, ...asked.filter((exchange) => exchange.chat === activeId)];
  const newest = exchanges.at(-1)?.key;

  const ready = documents.data?.filter((d) => d.status === "ready").length ?? 0;
  const working = documents.data?.filter(isWorking).length ?? 0;
  const nothingToSearch = !!documents.data && ready === 0;

  function update(key: string, change: Partial<Exchange>) {
    setAsked((all) => all.map((e) => (e.key === key ? { ...e, ...change } : e)));
  }

  const ask = useMutation({
    mutationFn: ({
      key,
      chat,
      question,
      signal,
    }: {
      key: string;
      chat: string;
      question: string;
      signal: AbortSignal;
    }) =>
      askStreaming(api, slug, { question, conversationId: chat }, signal, (partial) => {
        if (!signal.aborted) update(key, { partial });
      }),
    onSuccess: (answer, { key }) => {
      update(key, { answer });
      // Only marks it: the answer is on the page already.
      void queries.invalidateQueries({ queryKey: keys.history(slug), refetchType: "none" });
      void queries.invalidateQueries({ queryKey: keys.conversations(slug) });
    },
    onError: (error, { key, signal }) =>
      update(key, signal.aborted ? { stopped: true } : { error }),
  });

  function start(key: string, chat: string, question: string) {
    running.current = new AbortController();
    ask.mutate({ key, chat, question, signal: running.current.signal });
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

  /** The chat a question goes to. Someone quick can ask before the list of chats has
   * arrived, and the question still belongs in their latest one. */
  async function chatToAskIn(): Promise<string> {
    if (picked !== undefined) return picked ?? crypto.randomUUID();
    try {
      const chats = await queries.ensureQueryData(conversationsQuery);
      return chats[0]?.id ?? crypto.randomUUID();
    } catch {
      return crypto.randomUUID();
    }
  }

  async function submit(event?: FormEvent) {
    event?.preventDefault();
    const question = draft.trim();
    if (!question || ask.isPending || nothingToSearch || sending.current) return;
    sending.current = true;
    setDraft("");
    try {
      const chat = await chatToAskIn();
      const key = `asked-${asked.length}`;
      open(chat);
      setAsked((all) => [...all, { key, chat, question }]);
      start(key, chat, question);
    } finally {
      sending.current = false;
    }
  }

  /** Remembers a rating wherever the answer is kept, so it survives switching chats. */
  function rated({ key, answer }: Exchange, rating: Answer["rating"]) {
    update(key, { answer: { ...answer!, rating } });
    queries.setQueriesData<InfiniteData<PastAnswer[]>>(
      { queryKey: keys.history(slug) },
      (data) =>
        data && {
          ...data,
          pages: data.pages.map((page) =>
            page.map((past) => (past.id === answer!.id ? { ...past, rating } : past)),
          ),
        },
    );
  }

  function retry({ key, chat, question }: Exchange) {
    update(key, { partial: undefined, error: undefined, stopped: undefined });
    start(key, chat, question);
  }

  function onKeyDown(event: KeyboardEvent) {
    // isComposing: Enter also confirms a word when typing Japanese, Chinese, or Korean.
    if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
      event.preventDefault();
      void submit();
    }
  }

  if (documents.error && !documents.data && asked.length === 0) {
    return <LoadError error={documents.error} retry={() => documents.refetch()} />;
  }

  const chats = conversations.data ?? [];
  const activeChat = chats.find((chat) => chat.id === activeId);
  return (
    <main ref={main} aria-busy={loading} className="flex min-h-full">
      <ChatSidebar chats={chats} activeId={activeId} onOpen={open} />
      <div className="mx-auto flex min-w-0 max-w-5xl flex-1 flex-col px-4 sm:px-8">
        <div className="flex-1 pb-8">
          <div className="-mx-4 sm:-mx-8">
            <OrgTabs slug={slug} />
          </div>
          <div className="pt-8">
            <PageHeader
              title="Ask"
              description="Answers come only from the documents, with links to the passages they came from."
              action={<ChatMenu chats={chats} activeId={activeId} onOpen={open} />}
            />
          </div>
          {activeChat && <ChatTitle key={activeChat.id} slug={slug} chat={activeChat} />}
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
            (documents.isPending || loading ? (
              <Loading />
            ) : (
              <Welcome slug={slug} ready={ready} working={working > 0} canEdit={canEdit} />
            ))}
          {exchanges.map((exchange, index) => {
            const { answer, partial, error, stopped } = exchange;
            const searchQuery = (answer ?? partial)?.searchQuery;
            const view = answer ?? (partial?.answer ? { ...partial, answered: true } : null);
            const writing = !answer && !error && !stopped;
            return (
              <article
                key={exchange.key}
                ref={index === exchanges.length - 1 ? latest : undefined}
                className="scroll-mt-2 border-b py-8 last:min-h-[60vh] last:border-0 sm:py-10"
              >
                <div className="mb-4">
                  <h2 className="max-w-prose text-xl leading-snug font-semibold tracking-tight break-words whitespace-pre-wrap">
                    {exchange.question}
                  </h2>
                  {searchQuery && (
                    <p className="text-muted-foreground mt-1.5 flex max-w-prose items-start gap-1.5 text-sm break-words">
                      <Search aria-hidden className="mt-0.5 size-3.5 shrink-0" />
                      Searched for: {searchQuery}
                    </p>
                  )}
                  {exchange.askedAt && (
                    <p className="text-muted-foreground mt-1 text-xs">
                      {timeAgo(exchange.askedAt)}
                    </p>
                  )}
                </div>
                <div aria-live="polite" aria-busy={writing} className="space-y-4">
                  {view && <AnswerView slug={slug} answer={view} documents={documents.data} />}
                  {(error || stopped) && (
                    <div className="flex flex-wrap items-center gap-3">
                      {error ? (
                        <ErrorText error={error} />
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
                  )}
                  {writing && (
                    <div className="max-w-prose space-y-2.5">
                      {!view && <span className="sr-only">Searching your documents</span>}
                      {!view && <Skeleton className="h-4 w-full" />}
                      {!view && <Skeleton className="h-4 w-11/12" />}
                      <Skeleton className="h-4 w-2/3" />
                    </div>
                  )}
                </div>
                {answer?.answered && (
                  <Feedback
                    slug={slug}
                    answer={answer}
                    onRated={(rating) => rated(exchange, rating)}
                  />
                )}
              </article>
            );
          })}
        </div>

        <form
          onSubmit={submit}
          className="from-background via-background sticky bottom-0 bg-linear-to-t to-transparent pt-2 pb-[max(1rem,env(safe-area-inset-bottom))]"
        >
          <div className="bg-card border-input focus-within:border-ring focus-within:ring-ring/30 flex items-end gap-2 rounded-2xl border p-2 shadow-lg transition-[border-color,box-shadow] focus-within:ring-3">
            <Textarea
              aria-label="Your question"
              aria-describedby="question-hint"
              ref={box}
              placeholder="Ask a question about your documents"
              rows={1}
              maxLength={MAX_QUESTION}
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              onKeyDown={onKeyDown}
              className="max-h-48 min-h-10 resize-none border-0 bg-transparent px-2 text-base shadow-none focus-visible:ring-0 md:text-[0.9375rem] dark:bg-transparent"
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
          <p
            id="question-hint"
            className="text-muted-foreground mt-2.5 text-center text-xs text-pretty"
          >
            <Hint
              slug={slug}
              nothingToSearch={nothingToSearch}
              working={working}
              canEdit={canEdit}
            />
            {isMember && " Your organization's admins can see your questions, with your name."}
          </p>
        </form>
      </div>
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
  return "You can ask follow-up questions. Start a new chat for a new topic.";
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
      <Message as="h2" icon={MessageSquare} title="What would you like to know?">
        Answers come only from your {ready === 1 ? "document" : `${ready} documents`}, and every
        statement links to the passage it came from.
      </Message>
    );
  }
  if (!canEdit && !working) {
    return (
      <Message as="h2" icon={FileText} title="No documents yet">
        Your org admins add the documents that questions are answered from. You can ask as soon as
        the first one is ready.
      </Message>
    );
  }
  return (
    <Message
      as="h2"
      icon={working ? LoaderCircle : FileUp}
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
