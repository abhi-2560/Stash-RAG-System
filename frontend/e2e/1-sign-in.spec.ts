import { setupClerkTestingToken } from "@clerk/testing/playwright";
import { expect, test } from "@playwright/test";
import { API_URL } from "./environment";
import { testUser } from "./users";

for (const path of ["/", "/admin", "/t/default/chat", "/t/default/documents"]) {
  test(`${path} sends visitors to sign in`, async ({ page }) => {
    await page.goto(path);
    await expect(page).toHaveURL(/\/sign-in/);
    await expect(page.getByText("sources you can check")).toBeVisible();
  });
}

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
  // Clerk confirms new devices by email. This is the fixed code of +clerk_test addresses,
  // accepted only once Clerk has "sent" it.
  const sent = page.waitForResponse(/prepare_second_factor/);
  await page.getByRole("button", { name: "Continue", exact: true }).click();
  await sent;
  await page.getByLabel("Enter verification code").pressSequentially("424242");
  // Not invited yet: that happens in 2-roles.
  await expect(page.getByRole("heading", { name: "You don't have access" })).toBeVisible();

  await page.getByRole("button", { name: "Open user menu" }).click();
  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page).toHaveURL(/\/sign-in/);
  await page.goto("/");
  await expect(page).toHaveURL(/\/sign-in/);
});
