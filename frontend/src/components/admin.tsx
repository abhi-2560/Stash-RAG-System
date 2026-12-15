"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ChevronDown } from "lucide-react";
import Link from "next/link";
import { useState, type FormEvent } from "react";
import { ConfirmDialog, useDialog } from "@/components/confirm-dialog";
import { ErrorText, Loading, LoadError, Message } from "@/components/states";
import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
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
  if (me.error && !me.data) return <LoadError error={me.error} retry={() => me.refetch()} />;
  if (!me.data) return <Loading />;
  if (!me.data.isSuperAdmin) {
    return (
      <main>
        <Message title="Only the super admin can open this page" />
      </main>
    );
  }
  return <AdminPage />;
}

/** Adds someone to an organization, or changes their role there. */
function useSetMember() {
  const api = useApi();
  const refresh = useRefreshMembers();
  return useMutation({
    mutationFn: ({ slug, userId, role }: { slug: string; userId: string; role: Role }) =>
      unwrap(
        api.PUT("/admin/tenants/{tenant_slug}/members/{user_id}", {
          params: { path: { tenant_slug: slug, user_id: userId } },
          body: { role },
        }),
      ),
    onSuccess: (_, { slug }) => refresh(slug),
  });
}

function useRefreshMembers() {
  const queries = useQueryClient();
  return (slug: string) =>
    Promise.all([
      queries.invalidateQueries({ queryKey: keys.members(slug) }),
      queries.invalidateQueries({ queryKey: keys.users }),
      queries.invalidateQueries({ queryKey: keys.me }), // it may be your own access
    ]);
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
      <Waiting tenants={tenants.data ?? []} />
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
        {current && (
          <div className="min-w-0 space-y-4">
            <Organization key={current.id} tenant={current} />
            <Members key={`members-${current.id}`} tenant={current} />
          </div>
        )}
      </div>
    </main>
  );
}

/** People who signed up and can't do anything until they're added somewhere. */
function Waiting({ tenants }: { tenants: Tenant[] }) {
  const users = useUsers();
  const add = useSetMember();
  const waiting = users.data?.filter((user) => user.tenantCount === 0 && !user.isSuperAdmin) ?? [];
  if (waiting.length === 0) return null;
  return (
    <section aria-labelledby="waiting" className="bg-card rounded-lg border px-4 py-3">
      <h2 id="waiting" className="font-semibold">
        Waiting for access
      </h2>
      <ul className="mt-1 divide-y">
        {waiting.map((user) => (
          <li key={user.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
            <span className="min-w-0 wrap-anywhere">{user.email}</span>
            <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button
                  variant="outline"
                  disabled={add.isPending || tenants.length === 0}
                  aria-label={`Add ${user.email} to an organization`}
                >
                  Add to…
                  <ChevronDown className="text-muted-foreground" />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end" className="max-h-80 w-auto max-w-72 min-w-48">
                {tenants.map((tenant) => (
                  <DropdownMenuItem
                    key={tenant.id}
                    onSelect={() =>
                      add.mutate({ slug: tenant.slug, userId: user.id, role: "user" })
                    }
                  >
                    {tenant.name}
                  </DropdownMenuItem>
                ))}
              </DropdownMenuContent>
            </DropdownMenu>
          </li>
        ))}
      </ul>
      {add.error && <ErrorText error={add.error} />}
    </section>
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
  const [typed, setTyped] = useState("");
  const deletion = useDialog<Tenant>();
  const path = { params: { path: { tenant_slug: tenant.slug } } };

  const rename = useMutation({
    mutationFn: (name: string) =>
      unwrap(api.PATCH("/admin/tenants/{tenant_slug}", { ...path, body: { name } })),
    onSuccess: async () => {
      await Promise.all([
        queries.invalidateQueries({ queryKey: keys.tenants }),
        queries.invalidateQueries({ queryKey: keys.me }),
      ]);
      setName(null);
    },
  });

  async function remove() {
    await unwrap(api.DELETE("/admin/tenants/{tenant_slug}", path));
    // Another organization may get the same address later.
    queries.removeQueries({ queryKey: keys.documents(tenant.slug) });
    queries.removeQueries({ queryKey: keys.history(tenant.slug) });
    void queries.invalidateQueries({ queryKey: keys.users });
    void queries.invalidateQueries({ queryKey: keys.me });
    await queries.invalidateQueries({ queryKey: keys.tenants });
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
            <Button
              variant="ghost"
              className="text-destructive hover:text-destructive"
              aria-label={`Delete ${tenant.name}`}
              onClick={() => {
                setTyped("");
                deletion.show(tenant);
              }}
            >
              Delete
            </Button>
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
      <ConfirmDialog
        open={deletion.open}
        title={`Delete “${deletion.item?.name}”?`}
        description="This deletes all its documents, and every question its members asked. Members keep their accounts. This can't be undone."
        confirm="Delete organization"
        cancel="Keep organization"
        disabled={typed.trim() !== deletion.item?.name.trim()}
        action={remove}
        onClose={deletion.close}
      >
        <div className="space-y-1.5">
          <Label htmlFor="confirm-name" className="leading-normal wrap-anywhere">
            Type the name to confirm
          </Label>
          <Input
            id="confirm-name"
            autoComplete="off"
            value={typed}
            onChange={(event) => setTyped(event.target.value)}
          />
        </div>
      </ConfirmDialog>
    </header>
  );
}

function Members({ tenant }: { tenant: Tenant }) {
  const api = useApi();
  const refresh = useRefreshMembers();
  const members = useMembers(tenant.slug);
  const set = useSetMember();
  const toRemove = useDialog<Member>();
  const error = set.error ?? members.error;

  async function remove() {
    if (!toRemove.item) return;
    await unwrap(
      api.DELETE("/admin/tenants/{tenant_slug}/members/{user_id}", {
        params: { path: { tenant_slug: tenant.slug, user_id: toRemove.item.userId } },
      }),
    );
    await refresh(tenant.slug);
  }

  return (
    <section aria-labelledby="members" className="space-y-4">
      <h3 id="members" className="font-medium">
        Members
      </h3>
      {error && <ErrorText error={error} />}
      {members.data ? (
        <>
          <AddMember
            members={members.data}
            busy={set.isPending}
            onAdd={(userId, role) => set.mutate({ slug: tenant.slug, userId, role })}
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
                    disabled={set.isPending}
                    onChange={(role) =>
                      set.mutate({ slug: tenant.slug, userId: member.userId, role })
                    }
                  />
                  <Button
                    variant="ghost"
                    size="sm"
                    disabled={set.isPending}
                    aria-label={`Remove ${member.email}`}
                    onClick={() => toRemove.show(member)}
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
      <ConfirmDialog
        open={toRemove.open}
        title={`Remove ${toRemove.item?.email}?`}
        description={`They lose access to ${tenant.name} at once. You can add them again later.`}
        confirm="Remove member"
        cancel="Keep member"
        action={remove}
        onClose={toRemove.close}
      />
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

  if (users.error && !users.data) return <ErrorText error={users.error} />;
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
