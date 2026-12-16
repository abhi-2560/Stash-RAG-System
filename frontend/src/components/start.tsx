"use client";

import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { Loading, LoadError } from "@/components/states";
import { useMe } from "@/lib/queries";

/** Where logging in leads: each role's own dashboard. People without access, and suspended
 * organizations, are handled by the Shell around this. */
export function Start() {
  const router = useRouter();
  const me = useMe();

  let target: string | null = null;
  if (me.data?.tenant) target = `/t/${me.data.tenant.slug}/home`;
  else if (me.data?.persona === "super_admin") target = "/admin";

  useEffect(() => {
    if (target) router.replace(target);
  }, [router, target]);

  if (me.error && !me.data) return <LoadError error={me.error} retry={() => me.refetch()} />;
  return <Loading />;
}
