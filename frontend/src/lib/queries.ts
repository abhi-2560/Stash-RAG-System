"use client";

import { useQuery } from "@tanstack/react-query";
import { unwrap, useApi } from "./api";

export const keys = {
  me: ["me"] as const,
  documents: (slug: string) => ["documents", slug] as const,
  tenants: ["admin", "tenants"] as const,
  users: ["admin", "users"] as const,
  members: (slug: string) => ["admin", "members", slug] as const,
};

export function useMe() {
  const api = useApi();
  return useQuery({ queryKey: keys.me, queryFn: () => unwrap(api.GET("/me")) });
}

export function useDocuments(slug: string) {
  const api = useApi();
  return useQuery({
    queryKey: keys.documents(slug),
    queryFn: () =>
      unwrap(
        api.GET("/tenants/{tenant_slug}/documents", { params: { path: { tenant_slug: slug } } }),
      ),
    // Only while something is being processed.
    refetchInterval: ({ state }) =>
      state.data?.some((d) => d.status === "pending" || d.status === "processing") ? 3_000 : false,
  });
}

export function useTenants(enabled = true) {
  const api = useApi();
  return useQuery({
    queryKey: keys.tenants,
    queryFn: () => unwrap(api.GET("/admin/tenants")),
    enabled,
  });
}

export function useUsers() {
  const api = useApi();
  return useQuery({ queryKey: keys.users, queryFn: () => unwrap(api.GET("/admin/users")) });
}

export function useMembers(slug: string) {
  const api = useApi();
  return useQuery({
    queryKey: keys.members(slug),
    queryFn: () =>
      unwrap(
        api.GET("/admin/tenants/{tenant_slug}/members", {
          params: { path: { tenant_slug: slug } },
        }),
      ),
  });
}
