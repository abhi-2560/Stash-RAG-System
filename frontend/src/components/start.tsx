"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { Loading, LoadError, Message } from "@/components/states";
import { ApiError } from "@/lib/api";
import { useMe } from "@/lib/queries";

/** Sends people to their organization, and the super admin to the admin page. */
export function Start() {
  const router = useRouter();
  const me = useMe();
  const tenant = me.data?.tenant;

  let target: string | null = null;
  if (tenant?.status === "active") target = `/t/${tenant.slug}/chat`;
  else if (me.data?.persona === "super_admin") target = "/admin";

  useEffect(() => {
    if (target) router.replace(target);
  }, [router, target]);

  if (me.error && !me.data) {
    // Signed in without an invitation, or disabled: nothing to try again.
    if (me.error instanceof ApiError && me.error.status === 403) {
      return (
        <main role="alert">
          <Message title="You don't have access">{me.error.message}</Message>
        </main>
      );
    }
    return <LoadError error={me.error} retry={() => me.refetch()} />;
  }
  if (!me.data || target) return <Loading />;
  return (
    <main>
      <Message title="This organization is suspended">
        {tenant?.name} can&apos;t be used at the moment. Ask the platform administrator.
      </Message>
    </main>
  );
}
