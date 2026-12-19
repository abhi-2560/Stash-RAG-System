"use client";

import { useReverification, useUser } from "@clerk/nextjs";
import { isClerkAPIResponseError, isReverificationCancelledError } from "@clerk/nextjs/errors";
import { Check, KeyRound, LoaderCircle, Lock, X } from "lucide-react";
import { Dialog } from "radix-ui";
import { useState, type FormEvent, type ReactNode } from "react";
import { Card, Page, PageHeader, StatusBadge } from "@/components/page";
import { ErrorText, Loading, LoadError } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { timeAgo } from "@/lib/format";
import { useProfile } from "@/lib/queries";

const ROLES = {
  super_admin: "Super admin",
  org_admin: "Org admin",
  org_member: "Member",
} as const;

function formatDate(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "—";
  return date.toLocaleDateString("en", {
    day: "numeric",
    month: "short",
    year: "numeric",
  });
}

export function ProfileView() {
  const profile = useProfile();
  const { user, isLoaded } = useUser();
  const [manageOpen, setManageOpen] = useState(false);
  const [passwordSaved, setPasswordSaved] = useState(false);

  if (profile.error && !profile.data) {
    return <LoadError error={profile.error} retry={() => profile.refetch()} />;
  }
  if (!profile.data || !isLoaded) {
    return <Loading />;
  }

  const data = profile.data;
  const passwordEnabled = user?.passwordEnabled ?? true;

  return (
    <Page className="max-w-2xl">
      <PageHeader
        title="My profile"
        description="Your account details."
        action={
          <Button
            type="button"
            onClick={() => {
              setPasswordSaved(false);
              setManageOpen(true);
            }}
          >
            <KeyRound aria-hidden />
            Manage profile
          </Button>
        }
      />

      {passwordSaved && (
        <div
          role="status"
          className="bg-primary/10 text-primary ring-primary/20 flex items-center gap-2 rounded-xl px-4 py-3 text-sm font-medium ring-1 ring-inset"
        >
          <Check aria-hidden className="size-4 shrink-0" />
          Your password has been updated.
        </div>
      )}

      <Card>
        <dl className="divide-y text-sm">
          <DetailRow label="Mail ID" value={data.email} />
          <DetailRow label="Role" value={ROLES[data.persona]} />
          <DetailRow label="Status" value={<StatusBadge status={data.status} />} />
        </dl>
      </Card>

      <Card>
        <dl className="text-sm">
          <DetailRow
            label="Organization"
            value={data.tenant ? data.tenant.name : "Platform (no organization)"}
          />
        </dl>
      </Card>

      <Card>
        <dl className="text-sm">
          <DetailRow
            label="Joined"
            value={`${formatDate(data.createdAt)} (${timeAgo(data.createdAt)})`}
          />
        </dl>
      </Card>

      <ManageProfileDialog
        open={manageOpen}
        hasPassword={passwordEnabled}
        onClose={() => setManageOpen(false)}
        onSuccess={() => {
          setManageOpen(false);
          setPasswordSaved(true);
        }}
      />
    </Page>
  );
}

function DetailRow({ label, value }: { label: string; value: ReactNode }) {
  return (
    <div className="flex flex-col gap-1 py-2.5 first:pt-0 last:pb-0 sm:flex-row sm:items-center sm:justify-between sm:gap-4">
      <dt className="text-muted-foreground shrink-0">{label}</dt>
      <dd className="font-medium break-words sm:text-right">{value}</dd>
    </div>
  );
}

function ManageProfileDialog({
  open,
  hasPassword,
  onClose,
  onSuccess,
}: {
  open: boolean;
  hasPassword: boolean;
  onClose: () => void;
  onSuccess: () => void;
}) {
  const { user } = useUser();
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [error, setError] = useState<Error | null>(null);
  const [saving, setSaving] = useState(false);

  const updatePassword = useReverification(
    (params: { currentPassword?: string; newPassword: string }) => {
      if (!user) throw new Error("Your session is not ready. Try again.");
      return user.updatePassword(params);
    },
  );

  function reset() {
    setCurrentPassword("");
    setNewPassword("");
    setConfirmPassword("");
    setError(null);
  }

  function handleClose() {
    if (saving) return;
    reset();
    onClose();
  }

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    setError(null);

    if (hasPassword && !currentPassword) {
      setError(new Error("Enter your current password."));
      return;
    }
    if (newPassword.length < 8) {
      setError(new Error("New password must be at least 8 characters."));
      return;
    }
    if (newPassword !== confirmPassword) {
      setError(new Error("New passwords do not match."));
      return;
    }

    setSaving(true);
    try {
      await updatePassword({
        ...(hasPassword ? { currentPassword } : {}),
        newPassword,
      });
      reset();
      onSuccess();
    } catch (err) {
      if (isReverificationCancelledError(err)) {
        return;
      }
      if (isClerkAPIResponseError(err)) {
        const message = err.errors[0]?.longMessage || err.errors[0]?.message;
        setError(new Error(message || "Could not update your password."));
        return;
      }
      setError(err instanceof Error ? err : new Error("Could not update your password."));
    } finally {
      setSaving(false);
    }
  }

  return (
    <Dialog.Root open={open} onOpenChange={(next) => !next && handleClose()}>
      <Dialog.Portal>
        <Dialog.Overlay className="data-open:animate-in data-open:fade-in-0 data-closed:animate-out data-closed:fade-out-0 fixed inset-0 z-50 bg-black/45 duration-100 supports-backdrop-filter:backdrop-blur-xs" />
        <Dialog.Content className="bg-popover text-popover-foreground ring-foreground/10 data-open:animate-in data-open:fade-in-0 data-open:zoom-in-95 data-closed:animate-out data-closed:fade-out-0 data-closed:zoom-out-95 fixed top-1/2 left-1/2 z-50 grid max-h-[calc(100dvh-2rem)] w-full max-w-[calc(100%-2rem)] -translate-x-1/2 -translate-y-1/2 gap-4 overflow-y-auto rounded-2xl p-6 shadow-lg ring-1 duration-100 outline-none sm:max-w-md">
          <div className="flex items-start justify-between gap-4">
            <div className="space-y-1">
              <Dialog.Title className="text-base font-medium">Manage profile</Dialog.Title>
              <Dialog.Description className="text-muted-foreground text-sm">
                Change your password.
              </Dialog.Description>
            </div>
            <Dialog.Close asChild>
              <Button
                type="button"
                variant="ghost"
                size="icon-sm"
                aria-label="Close"
                disabled={saving}
              >
                <X />
              </Button>
            </Dialog.Close>
          </div>

          <form onSubmit={handleSubmit} className="space-y-4">
            {hasPassword && (
              <div className="space-y-1.5">
                <Label htmlFor="current-password">Current password</Label>
                <Input
                  id="current-password"
                  type="password"
                  autoComplete="current-password"
                  value={currentPassword}
                  onChange={(event) => setCurrentPassword(event.target.value)}
                  disabled={saving}
                  required
                />
              </div>
            )}
            <div className="space-y-1.5">
              <Label htmlFor="new-password">New password</Label>
              <Input
                id="new-password"
                type="password"
                autoComplete="new-password"
                value={newPassword}
                onChange={(event) => setNewPassword(event.target.value)}
                disabled={saving}
                minLength={8}
                required
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="confirm-password">Confirm new password</Label>
              <Input
                id="confirm-password"
                type="password"
                autoComplete="new-password"
                value={confirmPassword}
                onChange={(event) => setConfirmPassword(event.target.value)}
                disabled={saving}
                minLength={8}
                required
              />
            </div>

            {error && <ErrorText error={error} />}

            <div className="bg-muted/50 -mx-6 -mb-6 flex flex-col-reverse gap-2 rounded-b-2xl border-t px-6 py-4 sm:flex-row sm:justify-end">
              <Button type="button" variant="outline" onClick={handleClose} disabled={saving}>
                Cancel
              </Button>
              <Button type="submit" disabled={saving}>
                {saving ? (
                  <LoaderCircle aria-hidden className="motion-safe:animate-spin" />
                ) : (
                  <Lock aria-hidden />
                )}
                {saving ? "Updating…" : "Change password"}
              </Button>
            </div>
          </form>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
