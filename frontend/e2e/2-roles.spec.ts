import { expect, test, type Browser, type Page } from "@playwright/test";
import { addDocuments, ask, callApi, deleteDocument, dialog } from "./app";
import { signedIn, testUser, type Role } from "./users";

// One story in order: nobody has access, the owner gives it, and takes it away again.
test.describe.configure({ mode: "serial" });

const SLUG = "acme-united";

async function open(browser: Browser, role: Role, path: string): Promise<Page> {
  const context = await browser.newContext({ storageState: signedIn(role) });
  const page = await context.newPage();
  await page.goto(path);
  return page;
}

const choose = async (page: Page, label: string, option: string) => {
  await page.getByRole("combobox", { name: label, exact: true }).click();
  await page.getByRole("option", { name: option, exact: true }).click();
};

for (const role of ["member", "orgAdmin"] as const) {
  test(`${role} without an organization can't do anything`, async ({ browser }) => {
    const page = await open(browser, role, "/");
    await expect(page.getByRole("heading", { name: "You don't have access yet" })).toBeVisible();
    await expect(page.getByText(testUser(role).email)).toBeVisible();
    await expect(page.getByRole("link", { name: "Admin" })).toBeHidden();

    await page.goto("/t/default/documents");
    await expect(page.getByText("You don't have access to this organization.")).toBeVisible();
    await expect(page.getByRole("link", { name: "Ask", exact: true })).toBeHidden();
    await page.getByRole("button", { name: "Go to the start page" }).click();
    await expect(page.getByRole("heading", { name: "You don't have access yet" })).toBeVisible();
    await page.goto("/admin");
    await expect(page.getByText("Only the super admin can open this page")).toBeVisible();
  });
}

test("the owner creates an organization and adds both", async ({ browser }) => {
  const page = await open(browser, "owner", "/");
  await expect(page).toHaveURL(/\/admin$/); // a super admin without memberships starts here
  const waiting = page.getByRole("region", { name: "Waiting for access" });
  await expect(waiting).toContainText(testUser("member").email);
  await expect(waiting).toContainText(testUser("orgAdmin").email);

  await page.getByLabel("New organization").fill("Acme Ünited!");
  await expect(page.getByLabel("Address: /t/…")).toHaveValue(SLUG);
  await page.getByRole("button", { name: "Create organization" }).click();
  await expect(page.getByRole("heading", { name: "Acme Ünited!" })).toBeVisible();

  for (const [role, label] of [
    ["member", "User"],
    ["orgAdmin", "Org admin"],
  ] as const) {
    const { email } = testUser(role);
    await choose(page, "Person to add", email);
    await choose(page, "Role", label);
    await page.getByRole("button", { name: "Add member" }).click();
    await expect(page.getByRole("combobox", { name: `Role of ${email}` })).toHaveText(label);
  }
  await expect(waiting).toBeHidden();

  await page.getByLabel("New organization").fill("Again");
  await page.getByLabel("Address: /t/…").fill(SLUG);
  await page.getByRole("button", { name: "Create organization" }).click();
  await expect(page.getByText("That address is already taken.")).toBeVisible();
});

for (const role of ["member", "orgAdmin"] as const) {
  test(`${role} can upload, ask, and delete in their organization`, async ({ browser }) => {
    const page = await open(browser, role, "/");
    await expect(page).toHaveURL(`/t/${SLUG}/chat`);
    await expect(page.getByText("Add a document to get started")).toBeVisible();
    await addDocuments(page, SLUG, "operations.md");
    await page.getByRole("link", { name: "Ask", exact: true }).click();
    await expect(await ask(page, "How long are backups kept?")).toContainText("35 days");

    await page.getByRole("link", { name: "Documents", exact: true }).click();
    await deleteDocument(page, "operations");
  });

  test(`${role} can't reach admin functions or other organizations`, async ({ browser }) => {
    const page = await open(browser, role, `/t/${SLUG}/chat`);
    await expect(page.getByLabel("Your question")).toBeVisible();
    await expect(page.getByRole("link", { name: "Admin" })).toBeHidden();

    // Straight to the API with a valid token, as someone bypassing the page would.
    const self = testUser(role);
    const { body: me } = await callApi(page, "GET", "/me");
    expect(me).toMatchObject({ email: self.email, isSuperAdmin: false });
    for (const [method, path, body] of [
      ["GET", "/admin/users"],
      ["GET", "/admin/tenants"],
      ["POST", "/admin/tenants", { slug: "mine", name: "Mine" }],
      ["GET", `/admin/tenants/${SLUG}/members`],
      ["PUT", `/admin/tenants/default/members/${me.id}`, { role: "org_admin" }],
      ["DELETE", `/admin/tenants/${SLUG}/members/${me.id}`],
      ["GET", "/tenants/default/documents"],
      ["POST", "/tenants/default/query", { question: "Anything?" }],
      ["DELETE", `/tenants/default/documents/${me.id}`],
    ] as const) {
      const { status } = await callApi(page, method, path, body);
      expect(status, `${method} ${path}`).toBe(403);
    }
  });
}

test("the owner can open any organization, and only one at a time", async ({ browser }) => {
  const page = await open(browser, "owner", `/t/${SLUG}/documents`);
  await addDocuments(page, SLUG, "operations.md");
  await page.getByRole("button", { name: "Acme Ünited!" }).click();
  await page.getByRole("menuitem", { name: "Default" }).click();
  await expect(page).toHaveURL("/t/default/documents");
  await expect(page.getByText("No documents yet.")).toBeVisible();
});

test("a removed member loses access at once, even on an open page", async ({ browser }) => {
  const member = await open(browser, "member", `/t/${SLUG}/chat`);
  await expect(await ask(member, "How long are backups kept?")).toContainText("35 days");

  const { email } = testUser("member");
  const owner = await open(browser, "owner", "/admin");
  await owner.getByRole("button", { name: "Acme Ünited!", exact: true }).click();
  await choose(owner, `Role of ${testUser("orgAdmin").email}`, "User");
  await expect(
    owner.getByRole("combobox", { name: `Role of ${testUser("orgAdmin").email}` }),
  ).toHaveText("User");
  await owner.getByRole("button", { name: `Remove ${email}` }).click();
  await dialog(owner).getByRole("button", { name: "Remove member" }).click();
  await expect(owner.getByRole("region", { name: "Waiting for access" })).toContainText(email);

  await expect(await ask(member, "When do backups run?")).toContainText(
    "You don't have access to this organization.",
  );
  await member.goto("/");
  await expect(member.getByRole("heading", { name: "You don't have access yet" })).toBeVisible();
});
