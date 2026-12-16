"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { ConfirmDialog, useDialog } from "@/components/confirm-dialog";
import { Card, Page, PageHeader, StatusBadge } from "@/components/page";
import { OrgTabs } from "@/components/shell";
import { ErrorText, Loading, LoadError, Message } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { unwrap, useApi, type Member, type Persona } from "@/lib/api";
import { timeAgo } from "@/lib/format";
import { keys, useInvitations, useMe, useMembers, type PeopleScope } from "@/lib/queries";

export const PERSONAS: Record<Persona, string> = { org_admin: "Org admin", org_member: "Member" };

/** An org admin's page for the people of their own organization. */
export function OrgMembers({ slug }: { slug: string }) {
  const me = useMe();
  if (me.error && !me.data) return <LoadError error={me.error} retry={() => me.refetch()} />;
  if (!me.data) return <Loading />;
  const superAdmin = me.data.persona === "super_admin";
  if (!superAdmin && (me.data.persona !== "org_admin" || me.data.tenant?.slug !== slug)) {
    return (
      <main>
        <Message title="Only org admins can manage people" />
      </main>
    );
  }
  const scope: PeopleScope = { slug, by: superAdmin ? "super_admin" : "org_admin" };
  return (
    <>
      <OrgTabs slug={slug} />
      <Page>
        <PageHeader
          title="Members"
          description="Invite people by email, and choose what each person can do."
        />
        <Card>
          <Invitations scope={scope} />
        </Card>
        <Card>
          <Members scope={scope} myId={me.data.id} />
        </Card>
      </Page>
    </>
  );
}

export function Invitations({ scope }: { scope: PeopleScope }) {
  const api = useApi();
  const queries = useQueryClient();
  const invitations = useInvitations(scope);
  const [email, setEmail] = useState("");
  const [persona, setPersona] = useState<Persona>("org_member");
  const refresh = () => queries.invalidateQueries({ queryKey: keys.invitations(scope.slug) });
  const path = { tenant_slug: scope.slug };

  const invite = useMutation({
    mutationFn: () => {
      const body = { email: email.trim(), persona };
      return unwrap(
        scope.by === "super_admin"
          ? api.POST("/admin/tenants/{tenant_slug}/invitations", { params: { path }, body })
          : api.POST("/tenants/{tenant_slug}/invitations", { params: { path }, body }),
      );
    },
    onSuccess: async () => {
      setEmail("");
      await refresh();
    },
  });
  const sent = invite.data;

  const revoke = useMutation({
    mutationFn: (id: string) => {
      const params = { path: { ...path, invitation_id: id } };
      return unwrap(
        scope.by === "super_admin"
          ? api.DELETE("/admin/tenants/{tenant_slug}/invitations/{invitation_id}", { params })
          : api.DELETE("/tenants/{tenant_slug}/invitations/{invitation_id}", { params }),
      );
    },
    onSuccess: refresh,
  });

  function submit(event: FormEvent) {
    event.preventDefault();
    invite.mutate();
  }

  return (
    <section aria-labelledby="invitations" className="space-y-4">
      <h2 id="invitations" className="font-medium">
        Invitations
      </h2>
      <form onSubmit={submit} className="flex flex-wrap gap-2">
        <Input
          type="email"
          required
          maxLength={254}
          autoComplete="off"
          aria-label="Email to invite"
          placeholder="name@example.com"
          className="min-w-52 flex-1"
          value={email}
          onChange={(event) => setEmail(event.target.value)}
        />
        <PersonaSelect label="Invite as" value={persona} onChange={setPersona} />
        <Button type="submit" disabled={!email.trim() || invite.isPending}>
          Invite
        </Button>
      </form>
      {invite.error && <ErrorText error={invite.error} />}
      {sent && (
        <p role="status" className="text-sm">
          {sent.emailed
            ? `Invitation email sent to ${sent.email}.`
            : `No email was sent to ${sent.email}: ${sent.emailProblem ?? "Clerk refused it."} If they already have an account, signing in with this email is enough to join.`}
        </p>
      )}
      {revoke.error && <ErrorText error={revoke.error} />}
      {invitations.error && <ErrorText error={invitations.error} />}
      {invitations.data && invitations.data.length > 0 && (
        <ul className="divide-y border-y">
          {invitations.data.map((invitation) => (
            <li key={invitation.id} className="flex flex-wrap items-center gap-3 py-2.5">
              <span className="min-w-0 basis-full break-words sm:flex-1 sm:basis-0">
                {invitation.email}
              </span>
              <span className="text-muted-foreground text-sm">
                {PERSONAS[invitation.persona]}
                {!invitation.expired && !invitation.emailed && " · not emailed"}
              </span>
              <StatusBadge status={invitation.expired ? "expired" : "invited"} />
              <Button
                variant="ghost"
                size="sm"
                disabled={revoke.isPending}
                aria-label={`Cancel the invitation for ${invitation.email}`}
                onClick={() => revoke.mutate(invitation.id)}
              >
                Cancel
              </Button>
            </li>
          ))}
        </ul>
      )}
      <p className="text-muted-foreground text-sm">
        Each person gets an email with a sign-up link, valid for 7 days. They join when they sign up
        or sign in with the invited email.
      </p>
    </section>
  );
}

/** Everyone in the organization. Only an org admin can disable people; myId is theirs. */
export function Members({ scope, myId }: { scope: PeopleScope; myId?: string }) {
  const api = useApi();
  const queries = useQueryClient();
  const members = useMembers(scope);
  const toDisable = useDialog<Member>();
  const canDisable = scope.by === "org_admin";
  const path = { tenant_slug: scope.slug };

  const refresh = () =>
    Promise.all([
      queries.invalidateQueries({ queryKey: keys.members(scope.slug) }),
      queries.invalidateQueries({ queryKey: keys.me }), // it may be your own persona
    ]);

  const setPersona = useMutation({
    mutationFn: ({ userId, persona }: { userId: string; persona: Persona }) => {
      const params = { path: { ...path, user_id: userId } };
      const body = { persona };
      return unwrap(
        scope.by === "super_admin"
          ? api.PUT("/admin/tenants/{tenant_slug}/members/{user_id}", { params, body })
          : api.PUT("/tenants/{tenant_slug}/members/{user_id}", { params, body }),
      );
    },
    onSuccess: refresh,
  });

  const setStatus = (userId: string, status: Member["status"]) =>
    unwrap(
      api.PUT("/tenants/{tenant_slug}/members/{user_id}/status", {
        params: { path: { ...path, user_id: userId } },
        body: { status },
      }),
    ).then(refresh);

  const enable = useMutation({ mutationFn: (userId: string) => setStatus(userId, "active") });
  const busy = setPersona.isPending || enable.isPending;
  const error = setPersona.error ?? enable.error ?? members.error;

  return (
    <section aria-labelledby="members" className="space-y-4">
      <h2 id="members" className="font-medium">
        Members
      </h2>
      {error && <ErrorText error={error} />}
      {members.data ? (
        members.data.length === 0 ? (
          <p className="text-muted-foreground">
            Nobody yet. People appear here once they accept an invitation.
          </p>
        ) : (
          <ul className="divide-y border-y">
            {members.data.map((member) => {
              const isMe = member.userId === myId;
              const disabled = member.status === "disabled";
              return (
                <li key={member.userId} className="flex flex-wrap items-center gap-3 py-2.5">
                  <div className="min-w-0 basis-full sm:flex-1 sm:basis-0">
                    <p className="break-words">
                      {member.name ? `${member.name} · ${member.email}` : member.email}
                      {isMe && <span className="text-muted-foreground"> (you)</span>}
                    </p>
                    <p className="text-muted-foreground text-sm">
                      {member.lastSeenAt
                        ? `Last seen ${timeAgo(member.lastSeenAt)}`
                        : "Not seen yet"}
                    </p>
                  </div>
                  <StatusBadge status={member.status} />
                  <PersonaSelect
                    label={`Role of ${member.email}`}
                    value={member.persona}
                    disabled={busy}
                    onChange={(persona) => setPersona.mutate({ userId: member.userId, persona })}
                  />
                  {canDisable &&
                    !isMe &&
                    (disabled ? (
                      <Button
                        variant="ghost"
                        size="sm"
                        disabled={busy}
                        aria-label={`Enable ${member.email}`}
                        onClick={() => enable.mutate(member.userId)}
                      >
                        Enable
                      </Button>
                    ) : (
                      <Button
                        variant="ghost"
                        size="sm"
                        className="text-destructive hover:text-destructive"
                        disabled={busy}
                        aria-label={`Disable ${member.email}`}
                        onClick={() => toDisable.show(member)}
                      >
                        Disable
                      </Button>
                    ))}
                </li>
              );
            })}
          </ul>
        )
      ) : (
        !members.error && <Skeleton className="h-24" />
      )}
      <p className="text-muted-foreground text-sm">
        Members ask questions and read documents. Org admins also add and delete documents, and
        manage people.
      </p>
      <ConfirmDialog
        open={toDisable.open}
        title={`Disable ${toDisable.item?.email}?`}
        description="They lose access at once, even on a page they have open. Nothing of theirs is deleted, and you can enable them again later."
        confirm="Disable"
        cancel="Keep access"
        action={() => setStatus(toDisable.item!.userId, "disabled")}
        onClose={toDisable.close}
      />
    </section>
  );
}

export function PersonaSelect({
  label,
  value,
  disabled,
  onChange,
}: {
  label: string;
  value: Persona;
  disabled?: boolean;
  onChange: (persona: Persona) => void;
}) {
  return (
    <Select
      value={value}
      disabled={disabled}
      onValueChange={(persona) => onChange(persona as Persona)}
    >
      <SelectTrigger aria-label={label} className="w-32">
        <SelectValue />
      </SelectTrigger>
      <SelectContent>
        {Object.entries(PERSONAS).map(([persona, name]) => (
          <SelectItem key={persona} value={persona}>
            {name}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}
