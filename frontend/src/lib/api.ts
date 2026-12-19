"use client";

import { useAuth } from "@clerk/nextjs";
import createClient, { type Client } from "openapi-fetch";
import { useMemo } from "react";
import type { components, paths } from "./api-schema";

export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

type Schemas = components["schemas"];
export type Me = Schemas["MeOut"];
export type Profile = Schemas["ProfileOut"];
export type Document = Schemas["DocumentOut"];
export type Answer = Schemas["QueryOut"];
export type PastAnswer = Schemas["PastQueryOut"];
export type Citation = Schemas["CitationOut"];
export type Tenant = Schemas["TenantOut"];
export type Member = Schemas["MemberOut"];
/** What an organization's people can be. The super admin is not one of them. */
export type Persona = Schemas["MemberIn"]["persona"];
/** What an org admin sees of an invitation. The super admin also sees whether it was emailed. */
export type OrgInvitation = Schemas["InvitationOut"];

/** The API said no. The message is safe to show. */
export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
    /** Set when the page must react to this particular error. */
    readonly code?: string,
  ) {
    super(message);
  }
}

/** A client that signs every request with a fresh Clerk token (they last a minute). */
export function useApi(): Client<paths> {
  const { getToken } = useAuth();
  return useMemo(() => {
    const client = createClient<paths>({ baseUrl: API_URL });
    client.use({
      async onRequest({ request }) {
        const token = await getToken();
        if (token) request.headers.set("Authorization", `Bearer ${token}`);
        return request;
      },
    });
    return client;
  }, [getToken]);
}

/** Return the data of an API call, or throw an ApiError worth showing. */
export async function unwrap<T>(
  call: Promise<{ data?: T; error?: unknown; response: Response }>,
): Promise<T> {
  let result;
  try {
    result = await call;
  } catch {
    throw new ApiError(0, "Can't reach the server. Check your connection and try again.");
  }
  if (!result.response.ok) {
    const { status } = result.response;
    throw new ApiError(status, describe(status, result.error), detailOf(result.error)?.code);
  }
  return result.data as T; // undefined for 204, where T is too
}

type Detail = { code?: string; message?: string };

function detailOf(error: unknown): Detail | undefined {
  const detail = (error as { detail?: unknown } | undefined)?.detail;
  return detail && typeof detail === "object" ? (detail as Detail) : undefined;
}

export function describe(status: number, error: unknown): string {
  if (status === 401) return "Your session has ended. Sign in again.";
  if (status === 413) return "The file is too large.";
  const detail = (error as { detail?: unknown } | undefined)?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail) && typeof detail[0]?.msg === "string") return detail[0].msg;
  return detailOf(error)?.message ?? "Something went wrong. Try again.";
}

/** Network problems and server errors may pass; a 403 or 404 won't. */
export function shouldRetry(failures: number, error: Error): boolean {
  const permanent = error instanceof ApiError && error.status >= 400 && error.status < 500;
  return !permanent && failures < 2;
}
