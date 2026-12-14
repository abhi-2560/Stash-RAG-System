"use client";

import { useAuth } from "@clerk/nextjs";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import { shouldRetry } from "@/lib/api";

/**
 * A different user gets a new cache, so nobody sees the previous person's data.
 *
 * Changing the key rebuilds the whole page and empties its fields. useAuth() has no user until
 * Clerk loads, so until then the key comes from the server, which already knows who it is.
 */
export function Providers({
  initialUserId,
  children,
}: {
  initialUserId: string;
  children: ReactNode;
}) {
  const { isLoaded, userId } = useAuth();
  return <Cache key={isLoaded ? userId : initialUserId}>{children}</Cache>;
}

function Cache({ children }: { children: ReactNode }) {
  const [client] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: { retry: shouldRetry, staleTime: 30_000, refetchOnWindowFocus: false },
        },
      }),
  );
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}
