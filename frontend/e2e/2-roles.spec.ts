import { expect, test, type Browser, type Page } from "@playwright/test";
import { addDocuments, ask, callApi, deleteDocument, dialog, row } from "./app";
import { signedIn, testUser, type Role } from "./users";

// One story in order: nobody has access, the owner invites them, and suspends the
// organization for a moment.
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

const NO_INVITATION = "You don't have access. Ask your administrator to invite you.";

for (const role of ["member", "orgAdmin"] as const) {
  test(`${role} without an invitation can't do anything`, async ({ browser }) => {
    const page = await open(browser, role, "/start");
    await expect(page.getByRole("heading", { name: "You don't have access" })).toBeVisible();
    await expect(page.getByText(NO_INVITATION)).toBeVisible();
    await expect(page.getByRole("link", { name: "Admin" })).toBeHidden();

    await page.goto("/t/default/documents");
    await expect(page.getByText(NO_INVITATION)).toBeVisible();
    await expect(page.getByRole("link", { name: "Ask", exact: true })).toBeHidden();
    await page.goto("/admin");
    await expect(page.getByText(NO_INVITATION)).toBeVisible();
  });
}

test("the owner creates an organization and invites both", async ({ browser }) => {
  const page = await open(browser, "owner", "/start");
  await expect(page).toHaveURL(/\/admin$/); // the super admin has no organization
  await page.getByRole("link", { name: "Organizations", exact: true }).click();
  await page.getByRole("button", { name: "New organization" }).click();
  await page.getByLabel("Organization name").fill("Acme Ünited!");
  await expect(page.getByLabel("Address: /t/…")).toHaveValue(SLUG);
  await page.getByRole("button", { name: "Create organization" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Acme Ünited!" })).toBeVisible();
  await page.getByRole("link", { name: "Invite people" }).click();

  const invitations = page.getByRole("region", { name: "Invitations" });
  for (const [role, label] of [
    ["member", "Member"],
    ["orgAdmin", "Org admin"],
  ] as const) {
    const { email } = testUser(role);
    await page.getByLabel("Email to invite").fill(email);
    await choose(page, "Invite as", label);
    await page.getByRole("button", { name: "Invite", exact: true }).click();
    await expect(invitations.getByRole("listitem").filter({ hasText: email })).toContainText(label);
    // They already have Clerk accounts, so Clerk sends no sign-up link: they just sign in.
    await expect(page.getByText(`No email was sent to ${email}`)).toBeVisible();
  }
  await page.getByLabel("Email to invite").fill(testUser("member").email);
  await page.getByRole("button", { name: "Invite", exact: true }).click();
  await expect(page.getByText("This person already has an open invitation.")).toBeVisible();

  await page.getByRole("link", { name: "Organizations", exact: true }).click();
  await page.getByRole("button", { name: "New organization" }).click();
  await page.getByLabel("Organization name").fill("Again");
  await page.getByLabel("Address: /t/…").fill(SLUG);
  await page.getByRole("button", { name: "Create organization" }).click();
  await expect(page.getByText("That address is already taken.")).toBeVisible();
});

test("a member without documents is told who adds them", async ({ browser }) => {
  const page = await open(browser, "member", "/start");
  await expect(page).toHaveURL(`/t/${SLUG}/home`);
  await expect(page.getByLabel("What do you want to know?")).toBeVisible();
  await page.getByRole("link", { name: "Ask", exact: true }).click();
  await expect(page.getByRole("heading", { name: "No documents yet" })).toBeVisible();
  await page.getByRole("link", { name: "Documents", exact: true }).click();
  await expect(page.getByText("No documents yet. Your org admins add the documents")).toBeVisible();
  await expect(page.getByLabel("Files to upload")).toHaveCount(0);
});

test("the org admin adds a document and asks", async ({ browser }) => {
  const page = await open(browser, "orgAdmin", "/start");
  await expect(page).toHaveURL(`/t/${SLUG}/home`);
  await expect(page.getByText("Documents ready")).toBeVisible();
  await page.getByRole("link", { name: "Ask", exact: true }).click();
  await expect(page.getByText("Add a document to get started")).toBeVisible();
  await addDocuments(page, SLUG, "operations.md");
  await page.getByRole("link", { name: "Ask", exact: true }).click();
  await expect(await ask(page, "How long are backups kept?")).toContainText("35 days");
});

test("a member reads and asks, but changes no documents", async ({ browser }) => {
  const page = await open(browser, "member", `/t/${SLUG}/documents`);
  await expect(row(page, "operations")).toContainText("Ready");
  await expect(page.getByLabel("Files to upload")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Delete operations" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: /^(Open|Download) operations$/ })).toBeVisible();

  await page.getByRole("link", { name: "Ask", exact: true }).click();
  await expect(await ask(page, "How long are backups kept?")).toContainText("35 days");

  // Straight to the API, as someone bypassing the page would.
  const { body: documents } = await callApi(page, "GET", `/tenants/${SLUG}/documents`);
  for (const [method, path] of [
    ["DELETE", `/tenants/${SLUG}/documents/${documents[0].id}`],
    ["POST", `/tenants/${SLUG}/documents/${documents[0].id}/retry`],
  ] as const) {
    const { status, body } = await callApi(page, method, path);
    expect([status, body.detail], `${method} ${path}`).toEqual([
      403,
      "Only org admins can do this.",
    ]);
  }
});

test("the org admin deletes the document", async ({ browser }) => {
  const page = await open(browser, "orgAdmin", `/t/${SLUG}/documents`);
  await deleteDocument(page, "operations");
});

for (const role of ["member", "orgAdmin"] as const) {
  test(`${role} can't reach admin functions or other organizations`, async ({ browser }) => {
    const page = await open(browser, role, `/t/${SLUG}/chat`);
    await expect(page.getByLabel("Your question")).toBeVisible();
    await expect(page.getByRole("link", { name: "Organizations" })).toBeHidden();

    // Straight to the API with a valid token, as someone bypassing the page would.
    const self = testUser(role);
    const { body: me } = await callApi(page, "GET", "/me");
    const persona = role === "orgAdmin" ? "org_admin" : "org_member";
    expect(me).toMatchObject({ email: self.email, persona, tenant: { slug: SLUG } });
    for (const [method, path, body] of [
      ["GET", "/admin/tenants"],
      ["POST", "/admin/tenants", { slug: "mine", name: "Mine" }],
      ["GET", `/admin/tenants/${SLUG}/members`],
      ["PUT", `/admin/tenants/${SLUG}/members/${me.id}`, { persona: "org_admin" }],
      ["POST", `/admin/tenants/${SLUG}/invitations`, { email: "x@example.com", persona }],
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
  await page.getByRole("link", { name: "Organizations", exact: true }).click();
  await page.getByRole("link", { name: /Default/ }).click();
  await page
    .getByRole("navigation", { name: "Organization" })
    .getByRole("link", { name: "Documents" })
    .click();
  await expect(page).toHaveURL("/t/default/documents");
  await expect(page.getByText("No documents yet.")).toBeVisible();
});

test("the owner sees who joined, and changes who the org admin is", async ({ browser }) => {
  const owner = await open(browser, "owner", `/t/${SLUG}/members`);
  await expect(
    owner.getByRole("region", { name: "Invitations" }).getByRole("listitem"),
  ).toHaveCount(0);
  const admin = owner.getByRole("combobox", { name: `Role of ${testUser("orgAdmin").email}` });
  const member = owner.getByRole("combobox", { name: `Role of ${testUser("member").email}` });
  await expect(admin).toHaveText("Org admin");
  await expect(member).toHaveText("Member");

  // Demoting asks first, and saying no changes nothing.
  await choose(owner, `Role of ${testUser("orgAdmin").email}`, "Member");
  await dialog(owner).getByRole("button", { name: "Keep as org admin" }).click();
  await expect(dialog(owner)).toBeHidden();
  await expect(admin).toHaveText("Org admin");

  await choose(owner, `Role of ${testUser("orgAdmin").email}`, "Member"); // the only one
  await dialog(owner).getByRole("button", { name: "Make member" }).click();
  await expect(
    dialog(owner).getByText("The organization needs at least one active org admin."),
  ).toBeVisible();
  await dialog(owner).getByRole("button", { name: "Keep as org admin" }).click();
  await expect(dialog(owner)).toBeHidden();

  await choose(owner, `Role of ${testUser("member").email}`, "Org admin");
  await expect(member).toHaveText("Org admin");
  await choose(owner, `Role of ${testUser("orgAdmin").email}`, "Member");
  await dialog(owner).getByRole("button", { name: "Make member" }).click();
  await expect(admin).toHaveText("Member");
  // Back as they were, for the files that follow.
  await choose(owner, `Role of ${testUser("orgAdmin").email}`, "Org admin");
  await choose(owner, `Role of ${testUser("member").email}`, "Member");
  await dialog(owner).getByRole("button", { name: "Make member" }).click();
  await expect(member).toHaveText("Member");
});

test("the org admin disables a member, who is shut out at once, and enables them again", async ({
  browser,
}) => {
  const member = await open(browser, "member", `/t/${SLUG}/chat`);
  await expect(member.getByRole("link", { name: "Members" })).toBeHidden();
  await expect(await ask(member, "How long are backups kept?")).toContainText("35 days");

  const admin = await open(browser, "orgAdmin", `/t/${SLUG}/chat`);
  await admin.getByRole("link", { name: "Members" }).click();
  await expect(admin).toHaveURL(`/t/${SLUG}/members`);
  const { email } = testUser("member");
  const self = testUser("orgAdmin").email;
  await expect(admin.getByRole("listitem").filter({ hasText: self })).toContainText("(you)");
  await expect(admin.getByRole("button", { name: `Disable ${self}` })).toHaveCount(0);

  // Demoting yourself says what it costs, before anything happens.
  await choose(admin, `Role of ${self}`, "Member");
  await expect(dialog(admin)).toContainText("You can't undo this yourself");
  await dialog(admin).getByRole("button", { name: "Keep as org admin" }).click();
  await expect(dialog(admin)).toBeHidden();
  await expect(admin.getByRole("combobox", { name: `Role of ${self}` })).toHaveText("Org admin");

  // Inviting someone who is already on the platform, outside this organization, looks like
  // inviting anyone else.
  const outsider = testUser("owner").email;
  await admin.getByLabel("Email to invite").fill(outsider);
  await admin.getByRole("button", { name: "Invite", exact: true }).click();
  await expect(admin.getByText(`${outsider} is invited.`)).toBeVisible();
  const invited = admin.getByRole("listitem").filter({ hasText: outsider });
  await expect(invited).toContainText("Invited");
  await expect(admin.getByText(/already has an account|not emailed|No email was sent/)).toHaveCount(
    0,
  );
  await admin.getByRole("button", { name: `Cancel the invitation for ${outsider}` }).click();
  await dialog(admin).getByRole("button", { name: "Cancel invitation" }).click();
  await expect(invited).toHaveCount(0);

  await admin.getByRole("button", { name: `Disable ${email}` }).click();
  await dialog(admin).getByRole("button", { name: "Disable" }).click();
  await expect(admin.getByRole("button", { name: `Enable ${email}` })).toBeVisible();
  await expect(admin.getByRole("listitem").filter({ hasText: email })).toContainText("Disabled");

  await expect(await ask(member, "When do backups run?")).toContainText(
    "Your account has been disabled.",
  );
  await member.goto("/start");
  await expect(member.getByText("Your account has been disabled.")).toBeVisible();

  await admin.getByRole("button", { name: `Enable ${email}` }).click();
  await expect(admin.getByRole("button", { name: `Disable ${email}` })).toBeVisible();
  await member.goto("/start");
  await expect(member).toHaveURL(`/t/${SLUG}/home`);
  await member.goto(`/t/${SLUG}/members`);
  await expect(member.getByText("Only org admins can manage people")).toBeVisible();
  await member.getByRole("link", { name: "Go to my dashboard" }).click();
  await expect(member).toHaveURL(`/t/${SLUG}/home`);
});

test("suspending shuts people out at once, even on an open page", async ({ browser }) => {
  const member = await open(browser, "member", `/t/${SLUG}/chat`);
  await expect(await ask(member, "How long are backups kept?")).toContainText("35 days");

  const owner = await open(browser, "owner", `/admin/organizations/${SLUG}`);
  await owner.getByRole("button", { name: "Suspend Acme Ünited!" }).click();
  await dialog(owner).getByRole("button", { name: "Suspend organization" }).click();
  await expect(owner.getByText("Suspended: its people can't use it")).toBeVisible();

  await expect(await ask(member, "When do backups run?")).toContainText(
    "This organization is suspended.",
  );
  await member.goto("/start");
  await expect(
    member.getByRole("heading", { name: "This organization is suspended" }),
  ).toBeVisible();

  await owner.getByRole("button", { name: "Make Acme Ünited! active again" }).click();
  await expect(owner.getByRole("button", { name: "Suspend Acme Ünited!" })).toBeVisible();
  await member.goto("/start");
  await expect(member).toHaveURL(`/t/${SLUG}/home`);
});

test("a question started on the home page arrives in Ask, ready to send", async ({ browser }) => {
  const page = await open(browser, "member", "/start");
  await page.getByLabel("What do you want to know?").fill("How long are backups kept?");
  await page.getByRole("button", { name: "Continue" }).click();
  await expect(page).toHaveURL(`/t/${SLUG}/chat`);
  await expect(page.getByLabel("Your question")).toHaveValue("How long are backups kept?");
  await expect(page.getByText("admins can see your questions, with your name")).toBeVisible();
});
