"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState, type FormEvent } from "react";
import { InlineError, LoadError, Message } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { unwrap, useApi, type Member, type Role, type Tenant } from "@/lib/api";
import { slugify } from "@/lib/format";
import { keys, useMe, useMembers, useTenants, useUsers } from "@/lib/queries";
import { cn } from "@/lib/utils";

const ROLES: Record<Role, string> = { org_admin: "Org admin", user: "User" };

/** The API enforces who may be here; this only avoids showing a page full of errors. */
export function Admin() {
  const me = useMe();
  if (me.error) return <LoadError error={me.error} retry={() => me.refetch()} />;
  if (!me.data) return null;
  if (!me.data.isSuperAdmin) {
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
      <Waiting />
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
                </button>
              </li>
            ))}
          </ul>
          <CreateTenant onCreated={setSelected} />
        </section>
        {current && <Members key={current.id} tenant={current} />}
      </div>
    </main>
  );
}

/** People who signed up and can't do anything until they're added somewhere. */
function Waiting() {
  const users = useUsers();
  const waiting = users.data?.filter((user) => user.tenantCount === 0 && !user.isSuperAdmin) ?? [];
  if (waiting.length === 0) return null;
  return (
    <p className="bg-card rounded-lg border px-4 py-3">
      <span className="font-medium">Waiting for access:</span>{" "}
      <span className="break-words">{waiting.map((user) => user.email).join(", ")}</span>
    </p>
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
        </div>
      )}
      {create.error && <InlineError>{create.error.message}</InlineError>}
      <Button type="submit" variant="outline" disabled={!name.trim() || create.isPending}>
        Create organization
      </Button>
    </form>
  );
}

function Members({ tenant }: { tenant: Tenant }) {
  const api = useApi();
  const queries = useQueryClient();
  const members = useMembers(tenant.slug);

  async function refresh() {
    await Promise.all([
      queries.invalidateQueries({ queryKey: keys.members(tenant.slug) }),
      queries.invalidateQueries({ queryKey: keys.users }),
      queries.invalidateQueries({ queryKey: keys.me }), // it may be your own access
    ]);
  }
  const path = (userId: string) => ({
    params: { path: { tenant_slug: tenant.slug, user_id: userId } },
  });
  const set = useMutation({
    mutationFn: ({ userId, role }: { userId: string; role: Role }) =>
      unwrap(
        api.PUT("/admin/tenants/{tenant_slug}/members/{user_id}", {
          ...path(userId),
          body: { role },
        }),
      ),
    onSuccess: refresh,
  });
  const remove = useMutation({
    mutationFn: (userId: string) =>
      unwrap(api.DELETE("/admin/tenants/{tenant_slug}/members/{user_id}", path(userId))),
    onSuccess: refresh,
  });
  const busy = set.isPending || remove.isPending;
  const error = set.error ?? remove.error ?? members.error;

  return (
    <section aria-labelledby="members" className="min-w-0 space-y-4">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 id="members" className="font-semibold break-words">
          Members of {tenant.name}
        </h2>
        <Link
          href={`/t/${tenant.slug}/documents`}
          className="text-primary text-sm font-medium hover:underline"
        >
          Open organization
        </Link>
      </div>
      {error && <InlineError>{error.message}</InlineError>}
      {members.data ? (
        <>
          <AddMember
            members={members.data}
            busy={busy}
            onAdd={(userId, role) => set.mutate({ userId, role })}
          />
          {members.data.length === 0 ? (
            <p className="text-muted-foreground">
              Nobody yet. People appear in the list once they have signed in.
            </p>
          ) : (
            <ul className="divide-y border-y">
              {members.data.map((member) => (
                <li key={member.userId} className="flex flex-wrap items-center gap-3 py-2.5">
                  <span className="min-w-0 basis-full break-words sm:flex-1 sm:basis-0">
                    {member.email}
                  </span>
                  <RoleSelect
                    label={`Role of ${member.email}`}
                    value={member.role}
                    disabled={busy}
                    onChange={(role) => set.mutate({ userId: member.userId, role })}
                  />
                  <Button
                    variant="ghost"
                    size="sm"
                    disabled={busy}
                    aria-label={`Remove ${member.email}`}
                    onClick={() => remove.mutate(member.userId)}
                  >
                    Remove
                  </Button>
                </li>
              ))}
            </ul>
          )}
          <p className="text-muted-foreground text-sm">
            Org admins and users can currently do the same things.
          </p>
        </>
      ) : (
        !members.error && <Skeleton className="h-24" />
      )}
    </section>
  );
}

function AddMember({
  members,
  busy,
  onAdd,
}: {
  members: Member[];
  busy: boolean;
  onAdd: (userId: string, role: Role) => void;
}) {
  const users = useUsers();
  const [userId, setUserId] = useState("");
  const [role, setRole] = useState<Role>("user");
  const memberIds = new Set(members.map((member) => member.userId));
  const candidates = users.data?.filter((user) => !memberIds.has(user.id)) ?? [];
  const chosen = candidates.some((user) => user.id === userId) ? userId : "";

  if (users.error) return <InlineError>{users.error.message}</InlineError>;
  if (candidates.length === 0) return null;
  return (
    <div className="flex flex-wrap gap-2">
      <Select value={chosen} onValueChange={setUserId}>
        <SelectTrigger aria-label="Person to add" className="min-w-52 flex-1">
          <SelectValue placeholder="Choose a person" />
        </SelectTrigger>
        <SelectContent>
          {candidates.map((user) => (
            <SelectItem key={user.id} value={user.id}>
              {user.email}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
      <RoleSelect label="Role" value={role} onChange={setRole} />
      <Button disabled={!chosen || busy} onClick={() => onAdd(chosen, role)}>
        Add member
      </Button>
    </div>
  );
}

function RoleSelect({
  label,
  value,
  disabled,
  onChange,
}: {
  label: string;
  value: Role;
  disabled?: boolean;
  onChange: (role: Role) => void;
}) {
  return (
    <Select value={value} disabled={disabled} onValueChange={(role) => onChange(role as Role)}>
      <SelectTrigger aria-label={label} className="w-32">
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        {Object.entries(ROLES).map(([role, name]) => (
          <SelectItem key={role} value={role}>
            {name}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}
