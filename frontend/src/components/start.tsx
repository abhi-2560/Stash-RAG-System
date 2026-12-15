"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { Loading, LoadError, Message } from "@/components/states";
import { Button } from "@/components/ui/button";
import { lastTenant } from "@/lib/last-tenant";
import { useMe } from "@/lib/queries";

/** Sends people to the organization they used last, or tells them they have none yet. */
export function Start() {
  const router = useRouter();
  const me = useMe({ waitForAccess: true });

  let target: string | null = null;
  if (me.data) {
    const slugs = me.data.memberships.map((membership) => membership.tenantSlug);
    const last = lastTenant.get();
    const slug = last && slugs.includes(last) ? last : slugs[0];
    target = slug ? `/t/${slug}/chat` : me.data.isSuperAdmin ? "/admin" : null;
  }

  useEffect(() => {
    if (target) router.replace(target);
  }, [router, target]);

  if (me.error && !me.data) return <LoadError error={me.error} retry={() => me.refetch()} />;
  if (!me.data || target) return <Loading />;
  return (
    <main>
      <Message
        title="You don't have access yet"
        action={
          <Button variant="outline" onClick={() => me.refetch()}>
            Check again
          </Button>
        }
      >
        You&apos;re signed in as {me.data.email}. Ask your administrator to add you to an
        organization. This page opens it as soon as they have.
      </Message>
    </main>
  );
}
