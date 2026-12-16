import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { STATE } from "./environment";

export const ROLES = ["owner", "orgAdmin", "member"] as const;
export type Role = (typeof ROLES)[number];
export type TestUser = { id: string; email: string; password: string };

/** Saved sign-in of a user, for `test.use({ storageState })`. */
export const signedIn = (role: Role) => join(STATE, `${role}.json`);

const USERS = join(STATE, "users.json");

export function saveUsers(users: Record<Role, TestUser>) {
  mkdirSync(STATE, { recursive: true });
  writeFileSync(USERS, JSON.stringify(users));
}

export function testUser(role: Role): TestUser {
  return (JSON.parse(readFileSync(USERS, "utf-8")) as Record<Role, TestUser>)[role];
}

// Clerk never sends mail to +clerk_test addresses.
export const testEmail = (role: Role, run: string) =>
  `raglab-e2e-${role.toLowerCase()}-${run}+clerk_test@example.com`;
const TEST_EMAIL = /^raglab-e2e-[a-z]+-[a-z0-9]+\+clerk_test@example\.com$/;

type ClerkUser = { id: string; created_at: number; email_addresses: { email_address: string }[] };

async function clerk<T>(method: string, path: string, body?: object): Promise<T> {
  const key = process.env.CLERK_SECRET_KEY;
  if (!key?.startsWith("sk_test_")) {
    throw new Error("Browser tests need the CLERK_SECRET_KEY of a Clerk development instance.");
  }
  const response = await fetch(`https://api.clerk.com/v1${path}`, {
    method,
    headers: { Authorization: `Bearer ${key}`, "Content-Type": "application/json" },
    body: body && JSON.stringify(body),
  });
  if (!response.ok) throw new Error(`Clerk ${method} ${path}: ${await response.text()}`);
  return (await response.json()) as T;
}

export async function createUser(email: string, password: string): Promise<TestUser> {
  const user = await clerk<ClerkUser>("POST", "/users", { email_address: [email], password });
  return { id: user.id, email, password };
}

/** Deletes test users at least this old. Nobody else: every address must match TEST_EMAIL. */
export async function deleteTestUsers({ olderThanMinutes }: { olderThanMinutes: number }) {
  const users = await clerk<ClerkUser[]>("GET", "/users?limit=500&query=raglab-e2e-");
  const cutoff = Date.now() - olderThanMinutes * 60_000;
  const ours = users.filter(
    (user) =>
      user.created_at <= cutoff &&
      user.email_addresses.length > 0 &&
      user.email_addresses.every((address) => TEST_EMAIL.test(address.email_address)),
  );
  for (const user of ours) await clerk("DELETE", `/users/${user.id}`);
  return ours.length;
}

/** The link Clerk would have emailed for this address's open invitation. */
export async function invitationLink(email: string): Promise<string> {
  const found = await clerk<{ email_address: string; url?: string }[] | { data: never[] }>(
    "GET",
    `/invitations?status=pending&query=${encodeURIComponent(email)}`,
  );
  const rows = (Array.isArray(found) ? found : found.data) as {
    email_address: string;
    url?: string;
  }[];
  const url = rows.find((row) => row.email_address === email)?.url;
  if (!url) throw new Error(`Clerk has no invitation link for ${email}`);
  return url;
}

/** Removes a test person who signed up during a test. */
export async function deleteTestUserByEmail(email: string) {
  if (!TEST_EMAIL.test(email)) throw new Error(`${email} is not a test user`);
  const users = await clerk<ClerkUser[]>(
    "GET",
    `/users?email_address=${encodeURIComponent(email)}`,
  );
  for (const user of users) await clerk("DELETE", `/users/${user.id}`);
}

export async function deleteUser(user: TestUser) {
  if (!TEST_EMAIL.test(user.email)) throw new Error(`${user.email} is not a test user`);
  await clerk("DELETE", `/users/${user.id}`);
}
