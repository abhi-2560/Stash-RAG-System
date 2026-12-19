"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Building2, ChevronRight, CirclePause, FileText, Plus, Users } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent, type ReactNode } from "react";
import { ConfirmDialog, useDialog } from "@/components/confirm-dialog";
import {
  Card,
  MoreLink,
  Page,
  PageHeader,
  SectionHeader,
  Stat,
  StatGrid,
  StatusBadge,
} from "@/components/page";
import { OrgTabs } from "@/components/shell";
import {
  DashboardLink,
  EmptyState,
  ErrorText,
  Loading,
  LoadError,
  Message,
} from "@/components/states";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { unwrap, useApi, type Tenant } from "@/lib/api";
import { slugify } from "@/lib/format";
import { keys, useMe, useSummary, useTenants } from "@/lib/queries";

/** The API enforces who may be here; this only avoids showing a page full of errors. */
function SuperAdminOnly({ children }: { children: ReactNode }) {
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
  return children;
}

export function AdminDashboard() {
  return (
    <SuperAdminOnly>
      <Dashboard />
    </SuperAdminOnly>
  );
}

function Dashboard() {
  const summary = useSummary();
  const tenants = useTenants();
  if (summary.error && !summary.data) {
    return <LoadError error={summary.error} retry={() => summary.refetch()} />;
  }
  const to = "/admin/organizations";
  // IDs are uuidv7, so they sort by creation time.
  const newest = tenants.data?.toSorted((a, b) => (a.id < b.id ? 1 : -1)).slice(0, 5);
  return (
    <Page>
      <PageHeader
        title="Dashboard"
        description="The whole platform at a glance."
        action={
          <Button asChild>
            <Link href={`${to}?new`}>
              <Plus /> New organization
            </Link>
          </Button>
        }
      />
      <StatGrid className="grid-cols-2 lg:grid-cols-4">
        <Stat
          icon={Building2}
          label="Active organizations"
          value={summary.data?.activeTenants}
          href={to}
        />
        <Stat
          icon={CirclePause}
          label="Suspended"
          value={summary.data?.suspendedTenants}
          href={to}
        />
        <Stat icon={Users} label="People" value={summary.data?.people} href={to} />
        <Stat icon={FileText} label="Documents" value={summary.data?.documents} href={to} />
      </StatGrid>
      <Card>
        <SectionHeader
          title="Recent organizations"
          action={<MoreLink href={to}>See all</MoreLink>}
        />
        {!newest ? (
          <Skeleton className="mt-3 h-16" />
        ) : newest.length === 0 ? (
          <EmptyState icon={Building2}>
            No organizations yet. Create one, then invite its first admin.
          </EmptyState>
        ) : (
          <TenantList tenants={newest} />
        )}
      </Card>
    </Page>
  );
}

function TenantList({ tenants }: { tenants: Tenant[] }) {
  return (
    <ul className="mt-2 divide-y">
      {tenants.map((tenant) => (
        <li key={tenant.id}>
          <Link
            href={`/admin/organizations/${tenant.slug}`}
            className="hover:bg-muted focus-visible:ring-ring group -mx-2 flex items-center gap-3 rounded-lg px-2 py-3 transition-colors outline-none focus-visible:ring-2"
          >
            <span
              aria-hidden
              className="bg-secondary text-secondary-foreground flex size-9 shrink-0 items-center justify-center rounded-lg text-sm font-semibold uppercase"
            >
              {tenant.name[0]}
            </span>
            <span className="min-w-0 flex-1">
              <span className="block font-medium wrap-anywhere">{tenant.name}</span>
              <span className="text-muted-foreground block font-mono text-xs wrap-anywhere">
                /t/{tenant.slug}
              </span>
            </span>
            <StatusBadge status={tenant.status} />
            <ChevronRight
              className="text-muted-foreground size-4 shrink-0 transition-transform group-hover:translate-x-0.5"
              aria-hidden
            />
          </Link>
        </li>
      ))}
    </ul>
  );
}

export function Organizations() {
  return (
    <SuperAdminOnly>
      <OrganizationList />
    </SuperAdminOnly>
  );
}

function OrganizationList() {
  const tenants = useTenants();
  // "?new" comes from the dashboard's button.
  const [creating, setCreating] = useState(
    () => typeof window !== "undefined" && new URLSearchParams(window.location.search).has("new"),
  );
  if (tenants.error && !tenants.data) {
    return <LoadError error={tenants.error} retry={() => tenants.refetch()} />;
  }
  return (
    <Page>
      <PageHeader
        title="Organizations"
        description="Each organization has its own people and its own documents."
        action={
          !creating && (
            <Button onClick={() => setCreating(true)}>
              <Plus /> New organization
            </Button>
          )
        }
      />
      {creating && <CreateTenant onCancel={() => setCreating(false)} />}
      <Card className="py-2 sm:py-2">
        {!tenants.data ? (
          <Skeleton className="my-3 h-20" />
        ) : tenants.data.length === 0 ? (
          <EmptyState icon={Building2}>
            No organizations yet. Create one, then invite its first admin.
          </EmptyState>
        ) : (
          <TenantList tenants={[...tenants.data]} />
        )}
      </Card>
    </Page>
  );
}

function CreateTenant({ onCancel }: { onCancel: () => void }) {
  const api = useApi();
  const router = useRouter();
  const queries = useQueryClient();
  const [name, setName] = useState("");
  const [customSlug, setCustomSlug] = useState<string | null>(null);
  const slug = customSlug ?? slugify(name);

  const create = useMutation({
    mutationFn: (body: { name: string; slug: string }) =>
      unwrap(api.POST("/admin/tenants", { body })),
    onSuccess: async (tenant) => {
      await queries.invalidateQueries({ queryKey: keys.tenants });
      onCancel();
      router.push(`/admin/organizations/${tenant.slug}`);
    },
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    create.mutate({ name: name.trim(), slug });
  }

  return (
    <Card>
      <form onSubmit={submit} className="max-w-md space-y-4" aria-label="New organization">
        <div>
          <h2 className="font-semibold">New organization</h2>
          <p className="text-muted-foreground mt-1 text-sm">
            After creating it, you can invite its first admin.
          </p>
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="tenant-name">Organization name</Label>
          <Input
            id="tenant-name"
            required
            autoFocus
            maxLength={200}
            autoComplete="off"
            placeholder="Acme Inc"
            value={name}
            onChange={(event) => setName(event.target.value)}
          />
        </div>
        {name.trim() && (
          <div className="space-y-1.5">
            <Label htmlFor="tenant-slug">Address: /t/…</Label>
            <Input
              id="tenant-slug"
              required
              maxLength={63}
              autoComplete="off"
              pattern="[a-z0-9]+(-[a-z0-9]+)*"
              title="Lowercase letters and numbers, separated by single hyphens"
              className="font-mono"
              value={slug}
              onChange={(event) => setCustomSlug(event.target.value)}
            />
            {!slug && (
              <p className="text-muted-foreground text-sm">
                Choose an address with the letters a–z, numbers, and hyphens.
              </p>
            )}
          </div>
        )}
        {create.error && <ErrorText error={create.error} />}
        <div className="flex gap-2">
          <Button type="submit" disabled={!name.trim() || !slug || create.isPending}>
            Create organization
          </Button>
          <Button type="button" variant="ghost" onClick={onCancel}>
            Cancel
          </Button>
        </div>
      </form>
    </Card>
  );
}

export function OrganizationOverview({ slug }: { slug: string }) {
  return (
    <SuperAdminOnly>
      <OrgTabs slug={slug} />
      <Overview slug={slug} />
    </SuperAdminOnly>
  );
}

function Overview({ slug }: { slug: string }) {
  const tenants = useTenants();
  if (tenants.error && !tenants.data) {
    return <LoadError error={tenants.error} retry={() => tenants.refetch()} />;
  }
  if (!tenants.data) return <Loading />;
  const tenant = tenants.data.find((t) => t.slug === slug);
  if (!tenant) {
    return (
      <main>
        <Message title="This organization doesn't exist." action={<DashboardLink />} />
      </main>
    );
  }
  return <Settings tenant={tenant} />;
}

function Settings({ tenant }: { tenant: Tenant }) {
  const api = useApi();
  const queries = useQueryClient();
  const [name, setName] = useState<string | null>(null); // while renaming
  const suspension = useDialog<Tenant>();
  const path = { params: { path: { tenant_slug: tenant.slug } } };
  const refresh = () =>
    Promise.all([
      queries.invalidateQueries({ queryKey: keys.tenants }),
      queries.invalidateQueries({ queryKey: keys.me }),
    ]);

  const rename = useMutation({
    mutationFn: (name: string) =>
      unwrap(api.PATCH("/admin/tenants/{tenant_slug}", { ...path, body: { name } })),
    onSuccess: async () => {
      await refresh();
      setName(null);
    },
  });

  const activate = useMutation({
    mutationFn: () =>
      unwrap(api.PATCH("/admin/tenants/{tenant_slug}", { ...path, body: { status: "active" } })),
    onSuccess: refresh,
  });

  async function suspend() {
    await unwrap(
      api.PATCH("/admin/tenants/{tenant_slug}", { ...path, body: { status: "suspended" } }),
    );
    await refresh();
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    if (name?.trim()) rename.mutate(name.trim());
  }

  const active = tenant.status === "active";
  return (
    <Page>
      <PageHeader
        title={tenant.name}
        description={<span className="font-mono text-xs">/t/{tenant.slug}</span>}
        action={
          <Button asChild>
            <Link href={`/t/${tenant.slug}/members`}>Invite people</Link>
          </Button>
        }
      />
      <Card className="flex flex-wrap items-center justify-between gap-x-8 gap-y-4">
        <div className="min-w-0 flex-1 basis-64">
          <h2 className="font-semibold">Name</h2>
          <p className="text-muted-foreground mt-1 text-sm">
            Shown to its people. The address stays the same when you rename.
          </p>
        </div>
        {name === null ? (
          <Button
            variant="outline"
            aria-label={`Rename ${tenant.name}`}
            onClick={() => {
              rename.reset();
              setName(tenant.name);
            }}
          >
            Rename
          </Button>
        ) : (
          <form onSubmit={submit} className="flex basis-full flex-wrap gap-2">
            <Input
              aria-label="New name"
              autoFocus
              required
              maxLength={200}
              autoComplete="off"
              className="min-w-52 flex-1"
              value={name}
              onChange={(event) => setName(event.target.value)}
              onKeyDown={(event) => event.key === "Escape" && setName(null)}
            />
            <Button type="submit" disabled={!name.trim() || rename.isPending}>
              Save
            </Button>
            <Button type="button" variant="ghost" onClick={() => setName(null)}>
              Cancel
            </Button>
          </form>
        )}
        {rename.error && name !== null && (
          <div className="basis-full">
            <ErrorText error={rename.error} />
          </div>
        )}
      </Card>
      <Card className="flex flex-wrap items-center justify-between gap-x-8 gap-y-4">
        <div className="min-w-0 flex-1 basis-64">
          <div className="flex items-center gap-2">
            <h2 className="font-semibold">Access</h2>
            <StatusBadge status={tenant.status} />
          </div>
          <p className="text-muted-foreground mt-1 text-sm">
            {active
              ? "Its people can log in and use it. Suspending blocks them without deleting anything."
              : "Suspended: its people can't use it until you make it active again."}
          </p>
        </div>
        {active ? (
          <Button
            variant="outline"
            className="text-destructive hover:text-destructive"
            aria-label={`Suspend ${tenant.name}`}
            onClick={() => suspension.show(tenant)}
          >
            Suspend
          </Button>
        ) : (
          <Button
            variant="outline"
            aria-label={`Make ${tenant.name} active again`}
            disabled={activate.isPending}
            onClick={() => activate.mutate()}
          >
            Make active
          </Button>
        )}
        {activate.error && (
          <div className="basis-full">
            <ErrorText error={activate.error} />
          </div>
        )}
      </Card>
      <ConfirmDialog
        open={suspension.open}
        title={`Suspend “${suspension.item?.name}”?`}
        description="Its people can't use it until you make it active again. Nothing is deleted."
        confirm="Suspend organization"
        cancel="Keep it active"
        action={suspend}
        onClose={suspension.close}
      />
    </Page>
  );
}
