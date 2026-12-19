"use client";

import { queryOptions, useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { unwrap, useApi, type Document } from "./api";
import type { components } from "./api-schema";

export type Conversation = components["schemas"]["ConversationOut"];

/** Your own chats in an organization, most recently used first. */
export function useConversations(slug: string) {
  return useQuery(useConversationsQuery(slug));
}

export function useConversationsQuery(slug: string) {
  const api = useApi();
  return queryOptions({
    queryKey: keys.conversations(slug),
    queryFn: () =>
      unwrap(
        api.GET("/tenants/{tenant_slug}/conversations", {
          params: { path: { tenant_slug: slug } },
        }),
      ),
    staleTime: Infinity, // the page refreshes it after each answer
  });
}

export const keys = {
  me: ["me"] as const,
  profile: ["me", "profile"] as const,
  documents: (slug: string) => ["documents", slug] as const,
  history: (slug: string) => ["history", slug] as const,
  conversations: (slug: string) => ["conversations", slug] as const,
  tenants: ["admin", "tenants"] as const,
  summary: ["admin", "summary"] as const,
  members: (slug: string) => ["members", slug] as const,
  invitations: (slug: string) => ["invitations", slug] as const,
};

/** Who is signed in. People without an invitation get a 403 here. */
export function useMe() {
  const api = useApi();
  return useQuery({ queryKey: keys.me, queryFn: () => unwrap(api.GET("/me")) });
}

/** Full profile details for the signed-in user. */
export function useProfile() {
  const api = useApi();
  return useQuery({ queryKey: keys.profile, queryFn: () => unwrap(api.GET("/me/profile")) });
}

/** Members only read documents; org admins and the super admin change them. False until
 * known, so members never see buttons that would fail. */
export function useCanEditDocuments(): boolean {
  const me = useMe();
  return !!me.data && me.data.persona !== "org_member";
}

export function useDocuments(slug: string) {
  const api = useApi();
  return useQuery({
    queryKey: keys.documents(slug),
    queryFn: () =>
      unwrap(
        api.GET("/tenants/{tenant_slug}/documents", { params: { path: { tenant_slug: slug } } }),
      ),
    refetchInterval: ({ state: { data } }) => {
      if (data?.some(isWorking)) return 3_000;
      // Nobody can ask until a first document is ready, and a colleague may add it.
      return data && !data.some((d) => d.status === "ready") ? 10_000 : false;
    },
  });
}

export const isWorking = (document: Document) =>
  document.status === "pending" || document.status === "processing";

const HISTORY_PAGE = 10;

/** Your own earlier questions, newest first: from one chat, or with no ID from all of them.
 * With null, there is no chat yet and nothing to load. */
export function useHistory(slug: string, conversationId?: string | null) {
  const api = useApi();
  return useInfiniteQuery({
    queryKey: [...keys.history(slug), conversationId ?? "all"],
    enabled: conversationId !== null,
    queryFn: ({ pageParam: before }) =>
      unwrap(
        api.GET("/tenants/{tenant_slug}/queries", {
          params: {
            path: { tenant_slug: slug },
            query: { limit: HISTORY_PAGE, before, conversationId: conversationId ?? undefined },
          },
        }),
      ),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (page) => (page.length < HISTORY_PAGE ? undefined : page.at(-1)?.id),
    staleTime: Infinity, // the page marks it outdated after each answer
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

export function useSummary() {
  const api = useApi();
  return useQuery({
    queryKey: keys.summary,
    queryFn: () => unwrap(api.GET("/admin/summary")),
    staleTime: 0,
  });
}

/** Where an organization's people are managed from: the super admin's Admin page, or the
 * organization's own Members page, by an org admin. */
export type PeopleScope = { slug: string; by: "super_admin" | "org_admin" };

export function useMembers({ slug, by }: PeopleScope) {
  const api = useApi();
  const params = { params: { path: { tenant_slug: slug } } };
  return useQuery({
    queryKey: keys.members(slug),
    queryFn: () =>
      unwrap(
        by === "super_admin"
          ? api.GET("/admin/tenants/{tenant_slug}/members", params)
          : api.GET("/tenants/{tenant_slug}/members", params),
      ),
  });
}

export function useInvitations({ slug, by }: PeopleScope) {
  const api = useApi();
  const params = { params: { path: { tenant_slug: slug } } };
  return useQuery({
    queryKey: keys.invitations(slug),
    queryFn: () =>
      unwrap(
        by === "super_admin"
          ? api.GET("/admin/tenants/{tenant_slug}/invitations", params)
          : api.GET("/tenants/{tenant_slug}/invitations", params),
      ),
    // So that accepted invitations disappear without a reload.
    refetchInterval: 10_000,
    refetchOnWindowFocus: "always",
  });
}
