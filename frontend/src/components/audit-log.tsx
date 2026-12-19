"use client";

import { useInfiniteQuery } from "@tanstack/react-query";
import { History } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { Avatar, Card, Page, PageHeader } from "@/components/page";
import {
  DashboardLink,
  EmptyState,
  ErrorText,
  Loading,
  LoadError,
  Message,
} from "@/components/states";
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
import { describeAudit, timeAgo } from "@/lib/format";
import { setSearchParam } from "@/lib/search-params";
import { useMe, useTenants } from "@/lib/queries";

type Entry = components["schemas"]["AuditEntryOut"];
type Category = "organizations" | "people" | "invitations" | "documents" | "visits";

const CATEGORIES: Record<Category | "changes", string> = {
  changes: "All changes",
  organizations: "Organizations",
  people: "Roles and access",
  invitations: "Invitations",
  documents: "Deleted documents",
  visits: "Super admin visits",
};
const EVERYWHERE = "*";
const PAGE_SIZE = 50;

export function AuditLog() {
  const me = useMe();
  if (me.error && !me.data) return <LoadError error={me.error} retry={() => me.refetch()} />;
  if (!me.data) return <Loading />;
  if (me.data.persona !== "super_admin") {
    return (
      <main>
        <Message title="Only the super admin can open this page" action={<DashboardLink />} />
      </main>
    );
  }
  return <Entries />;
}

function Entries() {
  const api = useApi();
  const tenants = useTenants();
  // In the address, so a reload or a shared link shows the same events.
  const params = useSearchParams();
  const kind = params.get("kind") ?? "";
  const category = (Object.hasOwn(CATEGORIES, kind) ? kind : "changes") as Category | "changes";
  const tenant = params.get("organization") ?? EVERYWHERE;

  const entries = useInfiniteQuery({
    queryKey: ["admin", "audit", category, tenant],
    queryFn: ({ pageParam: before }) =>
      unwrap(
        api.GET("/admin/audit-log", {
          params: {
            query: {
              before,
              limit: PAGE_SIZE,
              category: category === "changes" ? undefined : category,
              tenant: tenant === EVERYWHERE ? undefined : tenant,
            },
          },
        }),
      ),
    initialPageParam: undefined as number | undefined,
    getNextPageParam: (page) => (page.length < PAGE_SIZE ? undefined : page.at(-1)?.id),
    staleTime: 0,
  });
  const rows = entries.data?.pages.flat();

  return (
    <Page>
      <PageHeader title="Audit log" description="Who did what, and when. Newest first." />
      <div className="flex flex-wrap gap-2">
        <Select
          value={category}
          onValueChange={(value) => setSearchParam("kind", value === "changes" ? null : value)}
        >
          <SelectTrigger aria-label="Kind of event" className="w-52">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {Object.entries(CATEGORIES).map(([value, label]) => (
              <SelectItem key={value} value={value}>
                {label}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <Select
          value={tenant}
          onValueChange={(value) =>
            setSearchParam("organization", value === EVERYWHERE ? null : value)
          }
        >
          <SelectTrigger aria-label="Organization" className="w-52">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value={EVERYWHERE}>All organizations</SelectItem>
            {tenants.data?.map((option) => (
              <SelectItem key={option.id} value={option.slug}>
                {option.name}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>
      <Card className="py-2 sm:py-2">
        {entries.error && !rows ? (
          <div className="py-4">
            <ErrorText error={entries.error} />
          </div>
        ) : !rows ? (
          <Skeleton className="my-3 h-24" />
        ) : rows.length === 0 ? (
          <EmptyState icon={History}>Nothing here yet.</EmptyState>
        ) : (
          <ul aria-label="Events" className="divide-y">
            {rows.map((entry) => (
              <Row key={entry.id} entry={entry} />
            ))}
          </ul>
        )}
      </Card>
      {entries.hasNextPage && (
        <div className="text-center">
          <Button
            variant="outline"
            size="sm"
            disabled={entries.isFetchingNextPage}
            onClick={() => void entries.fetchNextPage()}
          >
            Show older events
          </Button>
        </div>
      )}
    </Page>
  );
}

function Row({ entry }: { entry: Entry }) {
  return (
    <li className="flex flex-wrap items-center gap-x-4 gap-y-1 py-3.5">
      <span className="max-sm:hidden">
        <Avatar name={entry.actorEmail} />
      </span>
      <div className="min-w-0 basis-full sm:flex-1 sm:basis-0">
        <p className="text-sm font-medium wrap-anywhere">{describeAudit(entry)}</p>
        <p className="text-muted-foreground mt-0.5 text-xs wrap-anywhere">
          {entry.actorEmail}
          {entry.tenantName && ` · ${entry.tenantName}`}
        </p>
      </div>
      <time
        dateTime={entry.createdAt}
        title={new Date(entry.createdAt).toLocaleString()}
        className="text-muted-foreground shrink-0 text-xs"
      >
        {timeAgo(entry.createdAt)}
      </time>
    </li>
  );
}
