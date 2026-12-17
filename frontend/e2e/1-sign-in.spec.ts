import { setupClerkTestingToken } from "@clerk/testing/playwright";
import { expect, test } from "@playwright/test";
import { API_URL } from "./environment";
import { testUser } from "./users";

for (const path of ["/start", "/admin", "/t/default/chat", "/t/default/documents"]) {
  test(`${path} sends visitors to sign in`, async ({ page }) => {
    await page.goto(path);
    await expect(page).toHaveURL(/\/sign-in/);
    await expect(page.getByText("sources you can check")).toBeVisible();
  });
}

test("visitors see the landing page, with ways to log in and sign up", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toContainText("sources you can check");
  await expect(page.getByRole("link", { name: "Log in" }).first()).toBeVisible();
  await page.getByRole("link", { name: "Sign up" }).first().click();
  await expect(page).toHaveURL(/\/sign-up/);
});

test("without an invitation link there is no sign-up form", async ({ page }) => {
  await page.goto("/sign-up");
  await expect(
    page.getByRole("heading", { name: "You need an invitation to sign up" }),
  ).toBeVisible();
  await expect(page.getByLabel("Password", { exact: true })).toHaveCount(0);
  await expect(page.getByLabel("Email address")).toHaveCount(0);
});

test("the API refuses requests without a token", async ({ request }) => {
  for (const path of ["/me", "/admin/tenants", "/tenants/default/documents"]) {
    expect((await request.get(API_URL + path)).status()).toBe(401);
  }
});

test("signing in with the form, then out", async ({ page }) => {
  const { email, password } = testUser("member");
  await setupClerkTestingToken({ page });
  await page.goto("/sign-in");
  await expect(page.getByLabel("Email address")).toHaveCSS("border-top-width", "1px"); // visible
  await page.getByLabel("Email address").fill(email);
  await page.getByRole("button", { name: "Continue", exact: true }).click();
  await page.getByLabel("Password", { exact: true }).fill(password);
  // Clerk may confirm a new device by email, depending on its settings. This is the fixed code
  // of +clerk_test addresses, accepted only once Clerk has "sent" it.
  const sent = page.waitForResponse(/prepare_second_factor/).catch(() => null);
  await page.getByRole("button", { name: "Continue", exact: true }).click();
  const code = page.getByLabel("Enter verification code");
  const inside = page.getByRole("heading", { name: "You don't have access" });
  await expect(code.or(inside)).toBeVisible();
  if (await code.isVisible()) {
    await sent;
    await code.pressSequentially("424242");
  }
  // Not invited yet: that happens in 2-roles.
  await expect(page.getByRole("heading", { name: "You don't have access" })).toBeVisible();

  await expect(page.getByRole("navigation", { name: "Main" })).toHaveCount(0);
  await page.getByRole("button", { name: "Log out" }).click();
  await expect(page.getByRole("link", { name: "Log in" }).first()).toBeVisible();
  await page.goto("/start");
  await expect(page).toHaveURL(/\/sign-in/);
});
