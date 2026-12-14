import { execFileSync } from "node:child_process";
import { clerk, clerkSetup } from "@clerk/testing/playwright";
import { test as setup } from "@playwright/test";
import { BACKEND, backendEnv } from "./environment";
import {
  ROLES,
  createUser,
  deleteTestUsers,
  saveUsers,
  signedIn,
  testEmail,
  type Role,
  type TestUser,
} from "./users";

setup("create Clerk users and sign them in", async ({ browser }) => {
  setup.setTimeout(120_000);
  await clerkSetup({
    publishableKey: process.env.NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY,
    secretKey: process.env.CLERK_SECRET_KEY,
    dotenv: false,
  });
  await deleteTestUsers({ olderThanMinutes: 60 }); // left behind by an interrupted run

  const run = Date.now().toString(36);
  const users = {} as Record<Role, TestUser>;
  for (const role of ROLES) {
    users[role] = await createUser(testEmail(role, run), `${crypto.randomUUID()}-Aa1`);
    saveUsers(users); // after each one, so cleanup knows about it whatever happens next
  }

  // The only way to become a super admin.
  const url = execFileSync("uv", ["run", "python", "-c", PRINT_DATABASE_URL], {
    cwd: BACKEND,
    env: { ...process.env, ...backendEnv },
  });
  execFileSync(
    "uv",
    [
      "run",
      "python",
      "-m",
      "app.seed",
      "--clerk-user-id",
      users.owner.id,
      "--email",
      users.owner.email,
    ],
    { cwd: BACKEND, env: { ...process.env, ...backendEnv, DATABASE_URL: url.toString().trim() } },
  );

  for (const role of ROLES) {
    const context = await browser.newContext();
    const page = await context.newPage();
    await page.goto("/sign-in");
    await clerk.signIn({ page, emailAddress: users[role].email });
    await context.storageState({ path: signedIn(role) });
    await context.close();
  }
});

const PRINT_DATABASE_URL = `
from sqlalchemy import make_url
from app.config import get_settings
url = make_url(get_settings().database_url).set(database="raglab_test_e2e")
print(url.render_as_string(hide_password=False))
`;
