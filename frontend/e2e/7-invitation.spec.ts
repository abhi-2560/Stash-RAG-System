import { setupClerkTestingToken } from "@clerk/testing/playwright";
import { expect, test } from "@playwright/test";
import { callApi } from "./app";
import { deleteTestUserByEmail, invitationLink, signedIn, testEmail, type Role } from "./users";

test.use({ storageState: signedIn("owner") });

test("someone invited signs up through the emailed link and lands in their organization", async ({
  page,
  browser,
}) => {
  test.setTimeout(120_000);
  const email = testEmail("invited" as Role, Date.now().toString(36));

  await page.goto("/admin/organizations");
  await page.getByRole("button", { name: "New organization" }).click();
  await page.getByLabel("Organization name").fill("Newcomers");
  await page.getByRole("button", { name: "Create organization" }).click();
  await page.getByRole("link", { name: "Invite people" }).click();
  await page.getByLabel("Email to invite").fill(email);
  await page.getByRole("button", { name: "Invite", exact: true }).click();
  await expect(page.getByText(`Invitation email sent to ${email}.`)).toBeVisible();

  const context = await browser.newContext({ storageState: { cookies: [], origins: [] } });
  const guest = await context.newPage();
  try {
    await setupClerkTestingToken({ page: guest });
    await guest.goto(await invitationLink(email));
    await expect(guest).toHaveURL(/\/sign-up/);
    await guest.getByLabel("Password", { exact: true }).fill(`${crypto.randomUUID()}-Aa1`);
    await guest.getByRole("button", { name: "Continue", exact: true }).click();
    await expect(guest).toHaveURL(/\/t\/newcomers\/home/, { timeout: 45_000 });
    await expect(guest.getByRole("link", { name: "Ask", exact: true })).toBeVisible();
    const { body: me } = await callApi(guest, "GET", "/me");
    expect(me).toMatchObject({ email, persona: "org_member", tenant: { slug: "newcomers" } });
  } finally {
    await context.close();
    await deleteTestUserByEmail(email);
  }
});
