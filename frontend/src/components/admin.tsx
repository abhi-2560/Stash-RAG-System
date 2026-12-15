"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState, type FormEvent } from "react";
import { ConfirmDialog, useDialog } from "@/components/confirm-dialog";
import { ErrorText, Loading, LoadError, Message } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Skeleton } from "@/components/ui/skeleton";
import { Invitations, Members } from "@/components/people";
import { unwrap, useApi, type Tenant } from "@/lib/api";
import { slugify } from "@/lib/format";
import { keys, useMe, useTenants } from "@/lib/queries";
import { cn } from "@/lib/utils";

/** The API enforces who may be here; this only avoids showing a page full of errors. */
export function Admin() {
  const me = useMe();
  if (me.error && !me.data) return <LoadError error={me.error} retry={() => me.refetch()} />;
  if (!me.data) return <Loading />;
  if (me.data.persona !== "super_admin") {
    return (
      <main>
        <Message title="Only the super admin can open this page" />
      </main>
    );
  }
  return <AdminPage />;
}

function AdminPage() {
  const tenants = useTenants();
  const [selected, setSelected] = useState<string | null>(null);

  if (tenants.error && !tenants.data) {
    return <LoadError error={tenants.error} retry={() => tenants.refetch()} />;
  }
  const current = tenants.data?.find((t) => t.slug === selected) ?? tenants.data?.[0];
  return (
    <main className="mx-auto max-w-5xl space-y-8 px-4 py-8">
      <h1 className="text-xl font-semibold">Admin</h1>
      <div className="grid gap-8 md:grid-cols-[16rem_minmax(0,1fr)]">
        <section aria-labelledby="organizations" className="space-y-4">
          <h2 id="organizations" className="font-semibold">
            Organizations
          </h2>
          {!tenants.data && <Skeleton className="h-20" />}
          <ul className="space-y-0.5">
            {tenants.data?.map((tenant) => (
              <li key={tenant.id}>
                <button
                  type="button"
                  aria-pressed={tenant.id === current?.id}
                  onClick={() => setSelected(tenant.slug)}
                  className={cn(
                    "focus-visible:ring-ring w-full cursor-pointer rounded-md px-3 py-2 text-left break-words outline-none focus-visible:ring-2",
                    tenant.id === current?.id ? "bg-secondary font-medium" : "hover:bg-muted",
                  )}
                >
                  {tenant.name}
                  {tenant.status === "suspended" && (
                    <span className="text-muted-foreground text-sm font-normal"> · suspended</span>
                  )}
                </button>
              </li>
            ))}
          </ul>
          <CreateTenant onCreated={setSelected} />
        </section>
        {current && (
          <div className="min-w-0 space-y-4">
            <Organization key={current.id} tenant={current} />
            <Invitations
              key={`invitations-${current.id}`}
              scope={{ slug: current.slug, by: "super_admin" }}
            />
            <Members
              key={`members-${current.id}`}
              scope={{ slug: current.slug, by: "super_admin" }}
            />
          </div>
        )}
      </div>
    </main>
  );
}

function CreateTenant({ onCreated }: { onCreated: (slug: string) => void }) {
  const api = useApi();
  const queries = useQueryClient();
  const [name, setName] = useState("");
  const [customSlug, setCustomSlug] = useState<string | null>(null);
  const slug = customSlug ?? slugify(name);

  const create = useMutation({
    mutationFn: (body: { name: string; slug: string }) =>
      unwrap(api.POST("/admin/tenants", { body })),
    onSuccess: async (tenant) => {
      setName("");
      setCustomSlug(null);
      await queries.invalidateQueries({ queryKey: keys.tenants });
      onCreated(tenant.slug);
    },
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    create.mutate({ name: name.trim(), slug });
  }

  return (
    <form onSubmit={submit} className="space-y-3 border-t pt-4">
      <div className="space-y-1.5">
        <Label htmlFor="tenant-name">New organization</Label>
        <Input
          id="tenant-name"
          required
          maxLength={200}
          autoComplete="off"
          placeholder="Name"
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
      <Button type="submit" variant="outline" disabled={!name.trim() || !slug || create.isPending}>
        Create organization
      </Button>
    </form>
  );
}

/** The selected organization's name, with everything that changes the organization itself. */
function Organization({ tenant }: { tenant: Tenant }) {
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

  return (
    <header className="space-y-2">
      {name === null ? (
        <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
          <div className="min-w-0">
            <h2 className="font-semibold wrap-anywhere">{tenant.name}</h2>
            <p className="text-muted-foreground font-mono text-xs wrap-anywhere">
              /t/{tenant.slug}
            </p>
            {tenant.status === "suspended" && (
              <p className="text-destructive text-sm">
                Suspended: its people can&apos;t use it until you make it active again.
              </p>
            )}
          </div>
          <div className="flex flex-wrap gap-2">
            <Button asChild variant="outline">
              <Link href={`/t/${tenant.slug}/documents`}>Open organization</Link>
            </Button>
            <Button
              variant="ghost"
              aria-label={`Rename ${tenant.name}`}
              onClick={() => {
                rename.reset();
                setName(tenant.name);
              }}
            >
              Rename
            </Button>
            {tenant.status === "active" ? (
              <Button
                variant="ghost"
                className="text-destructive hover:text-destructive"
                aria-label={`Suspend ${tenant.name}`}
                onClick={() => suspension.show(tenant)}
              >
                Suspend
              </Button>
            ) : (
              <Button
                variant="ghost"
                aria-label={`Make ${tenant.name} active again`}
                disabled={activate.isPending}
                onClick={() => activate.mutate()}
              >
                Make active
              </Button>
            )}
          </div>
        </div>
      ) : (
        <form onSubmit={submit} className="flex flex-wrap gap-2">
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
      {rename.error && name !== null && <ErrorText error={rename.error} />}
      {activate.error && <ErrorText error={activate.error} />}
      <ConfirmDialog
        open={suspension.open}
        title={`Suspend “${suspension.item?.name}”?`}
        description="Its people can't sign in to it or use its documents until you make it active again. Nothing is deleted."
        confirm="Suspend organization"
        cancel="Keep it active"
        action={suspend}
        onClose={suspension.close}
      />
    </header>
  );
}
