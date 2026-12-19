"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { LoaderCircle, Mail, Send, Users } from "lucide-react";
import { useState, type FormEvent } from "react";
import { ConfirmDialog, useDialog } from "@/components/confirm-dialog";
import { Avatar, Card, Page, PageHeader, SectionHeader, StatusBadge } from "@/components/page";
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
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { unwrap, useApi, type OrgInvitation, type Member, type Persona } from "@/lib/api";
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
        <Message title="Only org admins can manage people" action={<DashboardLink />} />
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
  const toCancel = useDialog<OrgInvitation>();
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
  // Only the super admin is told whether an email went out.
  const sent: (OrgInvitation & { emailed?: boolean; emailProblem?: string | null }) | undefined =
    invite.data;

  async function revoke(id: string) {
    const params = { path: { ...path, invitation_id: id } };
    await unwrap(
      scope.by === "super_admin"
        ? api.DELETE("/admin/tenants/{tenant_slug}/invitations/{invitation_id}", { params })
        : api.DELETE("/tenants/{tenant_slug}/invitations/{invitation_id}", { params }),
    );
    await refresh();
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    invite.mutate();
  }

  return (
    <section aria-labelledby="invitations" className="space-y-4">
      <SectionHeader id="invitations" title="Invitations" />
      <div>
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
            {invite.isPending ? <LoaderCircle className="motion-safe:animate-spin" /> : <Send />}
            Invite
          </Button>
        </form>
        {/* Always present: screen readers only announce changes to a region they already know. */}
        <p role="status" className={sent ? "mt-4 text-sm" : undefined}>
          {sent &&
            (sent.emailed === undefined
              ? `${sent.email} is invited. If no email reaches them in a few minutes, check the address and ask them to try logging in with it.`
              : sent.emailed
                ? `Invitation email sent to ${sent.email}.`
                : `No email was sent to ${sent.email}: ${sent.emailProblem ?? "Clerk refused it."} If they already have an account, signing in with this email is enough to join.`)}
        </p>
      </div>
      {invite.error && <ErrorText error={invite.error} />}
      {invitations.error && <ErrorText error={invitations.error} />}
      {invitations.data && invitations.data.length > 0 && (
        <ul className="divide-y border-y">
          {invitations.data.map((invitation) => (
            <li key={invitation.id} className="flex flex-wrap items-center gap-3 py-3">
              <span
                aria-hidden
                className="border-input text-muted-foreground flex size-9 shrink-0 items-center justify-center rounded-full border border-dashed max-sm:hidden"
              >
                <Mail className="size-4" />
              </span>
              <span className="min-w-0 basis-full text-sm font-medium break-words sm:flex-1 sm:basis-0">
                {invitation.email}
              </span>
              <span className="text-muted-foreground text-sm">
                {PERSONAS[invitation.persona]}
                {"emailed" in invitation &&
                  !invitation.expired &&
                  !invitation.emailed &&
                  " · not emailed"}
              </span>
              <StatusBadge status={invitation.expired ? "expired" : "invited"} />
              <Button
                variant="ghost"
                size="sm"
                aria-label={`Cancel the invitation for ${invitation.email}`}
                onClick={() => toCancel.show(invitation)}
              >
                Cancel
              </Button>
            </li>
          ))}
        </ul>
      )}
      <ConfirmDialog
        open={toCancel.open}
        title={`Cancel the invitation for ${toCancel.item?.email}?`}
        description="They won't be able to join with this invitation, and any link we emailed them for it will stop working. You can invite them again later."
        confirm="Cancel invitation"
        cancel="Keep invitation"
        action={() => revoke(toCancel.item!.id)}
        onClose={toCancel.close}
      />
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
  const toDemote = useDialog<Member>();
  const demotingMe = !!toDemote.item && toDemote.item.userId === myId;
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
      <SectionHeader id="members" title="Members" />
      {error && <ErrorText error={error} />}
      {members.data ? (
        members.data.length === 0 ? (
          <EmptyState icon={Users}>
            Nobody yet. People appear here once they accept an invitation.
          </EmptyState>
        ) : (
          <ul className="divide-y border-y">
            {members.data.map((member) => {
              const isMe = member.userId === myId;
              const disabled = member.status === "disabled";
              return (
                <li key={member.userId} className="flex flex-wrap items-center gap-3 py-3">
                  <span className="max-sm:hidden">
                    <Avatar name={member.name || member.email} />
                  </span>
                  <div className="min-w-0 basis-full sm:flex-1 sm:basis-0">
                    <p className="text-sm font-medium break-words">
                      {member.name ? `${member.name} · ${member.email}` : member.email}
                      {isMe && <span className="text-muted-foreground"> (you)</span>}
                    </p>
                    <p className="text-muted-foreground text-xs">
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
                    onChange={(persona) =>
                      persona === "org_member"
                        ? toDemote.show(member)
                        : setPersona.mutate({ userId: member.userId, persona })
                    }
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
        open={toDemote.open}
        title={demotingMe ? "Make yourself a member?" : `Make ${toDemote.item?.email} a member?`}
        description={
          demotingMe
            ? "You'll lose Members, Insights, and the ability to add or delete documents, straight away. You can't undo this yourself: another org admin would have to make you an admin again."
            : "They'll lose Members, Insights, and the ability to add or delete documents, straight away. You can make them an org admin again later."
        }
        confirm={demotingMe ? "Make me a member" : "Make member"}
        cancel="Keep as org admin"
        action={() =>
          setPersona.mutateAsync({ userId: toDemote.item!.userId, persona: "org_member" })
        }
        onClose={toDemote.close}
      />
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
