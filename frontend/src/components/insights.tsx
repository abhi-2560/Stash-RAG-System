"use client";

import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { Card, Page, PageHeader, StatusBadge } from "@/components/page";
import { OrgTabs } from "@/components/shell";
import { ErrorText, Loading, LoadError, Message } from "@/components/states";
import { Button } from "@/components/ui/button";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { unwrap, useApi } from "@/lib/api";
import type { components } from "@/lib/api-schema";
import { timeAgo } from "@/lib/format";
import { useMe } from "@/lib/queries";
import { cn } from "@/lib/utils";

type Question = components["schemas"]["AskedQuestionOut"];
type Outcome = Question["outcome"];

const PERIODS = { "7": "Last 7 days", "30": "Last 30 days", "90": "Last 90 days" };
const BADGES = { answered: "answered", no_answer: "noAnswer", error: "failed" } as const;
const PAGE_SIZE = 25;

export function Insights({ slug }: { slug: string }) {
  const me = useMe();
  if (me.error && !me.data) return <LoadError error={me.error} retry={() => me.refetch()} />;
  if (!me.data) return <Loading />;
  const { persona, tenant } = me.data;
  if (persona !== "super_admin" && (persona !== "org_admin" || tenant?.slug !== slug)) {
    return (
      <main>
        <Message title="Only org admins can see insights" />
      </main>
    );
  }
  return (
    <>
      <OrgTabs slug={slug} />
      <Questions slug={slug} />
    </>
  );
}

// Nothing here refetches by itself: for the super admin, every request is an audit entry.
function Questions({ slug }: { slug: string }) {
  const api = useApi();
  const [days, setDays] = useState(30);
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  const path = { tenant_slug: slug };

  const summary = useQuery({
    queryKey: ["insights", slug, days],
    queryFn: () =>
      unwrap(api.GET("/tenants/{tenant_slug}/insights", { params: { path, query: { days } } })),
    staleTime: 0,
  });
  const questions = useInfiniteQuery({
    queryKey: ["insights", slug, days, "questions", outcome],
    queryFn: ({ pageParam: before }) =>
      unwrap(
        api.GET("/tenants/{tenant_slug}/insights/questions", {
          params: {
            path,
            query: { days, before, limit: PAGE_SIZE, outcome: outcome ?? undefined },
          },
        }),
      ),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (page) => (page.length < PAGE_SIZE ? undefined : page.at(-1)?.id),
    staleTime: 0,
  });

  if (summary.error && !summary.data) {
    return <LoadError error={summary.error} retry={() => summary.refetch()} />;
  }
  const counts = summary.data;
  const filters = [
    [null, "All questions", counts && counts.answered + counts.noAnswer + counts.error],
    ["answered", "Answered", counts?.answered],
    ["no_answer", "No answer found", counts?.noAnswer],
    ["error", "Failed", counts?.error],
  ] as const;
  const rows = questions.data?.pages.flat();

  return (
    <Page>
      <PageHeader
        title="Insights"
        description="What people ask, and where the documents fall short."
        action={
          <Select value={String(days)} onValueChange={(value) => setDays(Number(value))}>
            <SelectTrigger aria-label="Period" className="w-40">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {Object.entries(PERIODS).map(([value, label]) => (
                <SelectItem key={value} value={value}>
                  {label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        }
      />
      <div
        role="group"
        aria-label="Filter by outcome"
        className="grid grid-cols-2 gap-4 lg:grid-cols-4"
      >
        {filters.map(([value, label, count]) => (
          <button
            key={label}
            type="button"
            aria-pressed={outcome === value}
            onClick={() => setOutcome(value)}
            className={cn(
              "bg-card focus-visible:ring-ring cursor-pointer rounded-xl border p-5 text-left outline-none focus-visible:ring-2",
              outcome === value ? "border-primary ring-primary ring-1" : "hover:border-ring",
            )}
          >
            <span className="text-muted-foreground block text-sm">{label}</span>
            {count === undefined ? (
              <Skeleton className="mt-2 h-9 w-12" />
            ) : (
              <span className="mt-1 block text-3xl font-semibold tabular-nums">{count}</span>
            )}
          </button>
        ))}
      </div>
      {outcome === "no_answer" && (
        <p className="text-sm">
          These are good hints for what to add.{" "}
          <Link href={`/t/${slug}/documents`} className="text-primary font-medium hover:underline">
            Go to documents
          </Link>
        </p>
      )}
      {outcome === "error" && (
        <p className="text-sm">
          These never got as far as an answer, usually because the AI service was busy or
          unavailable. They don&apos;t mean a document is missing.
        </p>
      )}
      <Card className="py-2">
        {questions.error && !rows ? (
          <div className="py-4">
            <ErrorText error={questions.error} />
          </div>
        ) : !rows ? (
          <Skeleton className="my-3 h-24" />
        ) : rows.length === 0 ? (
          <p className="text-muted-foreground py-8 text-center text-sm">
            {outcome ? "No questions like this in this period." : "No questions in this period."}
          </p>
        ) : (
          <ul aria-label="Questions" className="divide-y">
            {rows.map((row) => (
              <li key={row.id} className="flex flex-wrap items-start gap-x-4 gap-y-2 py-3.5">
                <div className="min-w-0 basis-full sm:flex-1 sm:basis-0">
                  <p className="text-sm font-medium break-words whitespace-pre-wrap">
                    {row.question}
                  </p>
                  {row.searchQuery && (
                    <p className="text-muted-foreground mt-1 text-sm break-words">
                      Follow-up, searched for: {row.searchQuery}
                    </p>
                  )}
                  <p className="text-muted-foreground mt-1 text-xs wrap-anywhere">
                    {row.bySuperAdmin
                      ? "Super admin"
                      : row.askerName
                        ? `${row.askerName} · ${row.askerEmail}`
                        : row.askerEmail}
                    {" · "}
                    {timeAgo(row.createdAt)}
                  </p>
                </div>
                <StatusBadge status={BADGES[row.outcome]} />
              </li>
            ))}
          </ul>
        )}
      </Card>
      {questions.hasNextPage && (
        <div className="text-center">
          <Button
            variant="outline"
            size="sm"
            disabled={questions.isFetchingNextPage}
            onClick={() => void questions.fetchNextPage()}
          >
            Show older questions
          </Button>
        </div>
      )}
    </Page>
  );
}
