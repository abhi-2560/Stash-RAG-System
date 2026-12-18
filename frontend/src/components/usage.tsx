"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Card, Page, PageHeader, StatusBadge } from "@/components/page";
import { DashboardLink, ErrorText, Loading, LoadError, Message } from "@/components/states";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { unwrap, useApi } from "@/lib/api";
import { fileSize, monthName, recentMonths, usd } from "@/lib/format";
import { useMe } from "@/lib/queries";
import { setSearchParam } from "@/lib/search-params";

export function Usage() {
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
  return <Report />;
}

function Report() {
  const api = useApi();
  const months = recentMonths(12);
  const asked = useSearchParams().get("month");
  const month = months.find((value) => value === asked) ?? months[0];
  const report = useQuery({
    queryKey: ["admin", "usage", month],
    queryFn: () => unwrap(api.GET("/admin/usage", { params: { query: { month } } })),
    staleTime: 0,
  });
  const rows = report.data?.tenants;
  const total = (field: "costUsd" | "questions" | "documents" | "storageBytes") =>
    rows?.reduce((sum, row) => sum + row[field], 0);
  const unpriced = rows?.some((row) => row.unpriced);
  const totals = [
    ["AI cost", total("costUsd"), usd],
    ["Questions", total("questions"), String],
    ["Documents now", total("documents"), String],
    ["Storage now", total("storageBytes"), fileSize],
  ] as const;

  return (
    <Page>
      <PageHeader
        title="Usage"
        description="What each organization has, and what its use of the AI model cost."
        action={
          <Select
            value={month}
            onValueChange={(value) => setSearchParam("month", value === months[0] ? null : value)}
          >
            <SelectTrigger aria-label="Month" className="w-44">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              {months.map((value) => (
                <SelectItem key={value} value={value}>
                  {monthName(value)}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        }
      />
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        {totals.map(([label, value, format]) => (
          <Card key={label}>
            <p className="text-muted-foreground text-sm">{label}</p>
            {value === undefined ? (
              <Skeleton className="mt-2 h-9 w-16" />
            ) : (
              <p className="mt-1 text-3xl font-semibold tabular-nums">{format(value)}</p>
            )}
          </Card>
        ))}
      </div>
      <Card className="overflow-x-auto py-2">
        {report.error && !rows ? (
          <div className="py-4">
            <ErrorText error={report.error} />
          </div>
        ) : !rows ? (
          <Skeleton className="my-3 h-24" />
        ) : (
          <table className="w-full min-w-xl text-sm">
            <caption className="sr-only">Usage by organization in {monthName(month)}</caption>
            <thead className="text-muted-foreground text-xs">
              <tr className="border-b">
                <th scope="col" className="py-2 pr-3 text-left font-medium">
                  Organization
                </th>
                {["People", "Documents", "Storage", "Questions", "Tokens", "Cost"].map((name) => (
                  <th key={name} scope="col" className="py-2 pl-3 text-right font-medium">
                    {name}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody className="divide-y">
              {rows.map((row) => (
                <tr key={row.tenantId}>
                  <th scope="row" className="py-3 pr-3 text-left font-medium">
                    <Link
                      href={`/admin/organizations/${row.slug}`}
                      className="focus-visible:ring-ring rounded-sm outline-none hover:underline focus-visible:ring-2"
                    >
                      {row.name}
                    </Link>
                    {row.status === "suspended" && (
                      <span className="ml-2">
                        <StatusBadge status="suspended" />
                      </span>
                    )}
                  </th>
                  {[
                    row.people,
                    row.documents,
                    fileSize(row.storageBytes),
                    row.questions,
                    (row.tokensIn + row.tokensOut).toLocaleString(),
                    `${usd(row.costUsd)}${row.unpriced ? " *" : ""}`,
                  ].map((value, index) => (
                    <td key={index} className="py-3 pl-3 text-right whitespace-nowrap tabular-nums">
                      {value}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
      <div className="text-muted-foreground space-y-1 text-sm">
        <p>
          Costs are Google&apos;s list prices. On the free tier you are not charged. People,
          documents and storage are as they are now; the rest is for {monthName(month)} (UTC).
        </p>
        <p>
          Tokens for searching and for processing documents are estimated from the text, and are
          likely low for languages other than English.
        </p>
        {unpriced && <p>* Some use was of a model without a price, so this cost is too low.</p>}
      </div>
    </Page>
  );
}
