import { expect, test, type Browser, type Page } from "@playwright/test";
import { addDocuments, ask, callApi, deleteDocument } from "./app";
import { signedIn, testUser, type Role } from "./users";

// Uses the organization, its org admin, and its member from 2-roles.
test.describe.configure({ mode: "serial" });

const SLUG = "acme-united";
const UNANSWERABLE = "Who won the football championship?";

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

test("an org admin sees what a member asked, and what had no answer", async ({ browser }) => {
  const admin = await open(browser, "orgAdmin", `/t/${SLUG}/documents`);
  await addDocuments(admin, SLUG, "operations.md");

  const member = await open(browser, "member", `/t/${SLUG}/chat`);
  await expect(member.getByText("admins can see your questions, with your name")).toBeVisible();
  await expect(await ask(member, "How long are backups kept?")).toContainText("35 days");
  const unanswered = await ask(member, UNANSWERABLE);
  await expect(unanswered).toContainText("I couldn't find an answer");
  await expect(unanswered).toContainText("ask your org admin to add a document");

  await admin.getByRole("link", { name: "Insights", exact: true }).click();
  await expect(admin).toHaveURL(`/t/${SLUG}/insights`);
  const questions = admin.getByRole("list", { name: "Questions" });
  const missed = questions.getByRole("listitem").filter({ hasText: UNANSWERABLE });
  await expect(missed).toContainText("No answer found");
  await expect(missed).toContainText(testUser("member").email);

  await admin.getByRole("button", { name: /^No answer found/ }).click();
  await expect(questions.getByRole("listitem").filter({ hasText: "35 days" })).toHaveCount(0);
  await expect(questions).not.toContainText("How long are backups kept?");
  await expect(admin.getByText("good hints for what to add")).toBeVisible();

  // Filters are in the address.
  await choose(admin, "Period", "Last 7 days");
  await expect(admin).toHaveURL(/show=no_answer/);
  await expect(admin).toHaveURL(/days=7/);
  await admin.reload();
  await expect(admin.getByRole("combobox", { name: "Period" })).toHaveText("Last 7 days");
  await expect(admin.getByRole("button", { name: /^No answer found/ })).toHaveAttribute(
    "aria-pressed",
    "true",
  );

  await admin.getByRole("button", { name: /^Answered/ }).click();
  await expect(questions).toContainText("How long are backups kept?");
  await expect(questions).not.toContainText(UNANSWERABLE);

  await admin.getByRole("button", { name: /^Failed/ }).click();
  await expect(admin.getByText("usually because the AI service was busy")).toBeVisible();
});

test("a member can't see insights", async ({ browser }) => {
  const page = await open(browser, "member", `/t/${SLUG}/insights`);
  await expect(page.getByText("Only org admins can see insights")).toBeVisible();
  await expect(page.getByRole("link", { name: "Insights" })).toHaveCount(0);
  for (const path of ["insights", "insights/questions"]) {
    const { status } = await callApi(page, "GET", `/tenants/${SLUG}/${path}`);
    expect(status).toBe(403);
  }
});

test("the super admin reads the audit log", async ({ browser }) => {
  const admin = await open(browser, "orgAdmin", `/t/${SLUG}/documents`);
  await deleteDocument(admin, "operations");

  const owner = await open(browser, "owner", "/admin");
  await owner.getByRole("link", { name: "Audit log", exact: true }).click();
  const events = owner.getByRole("list", { name: "Events" });
  const deletion = events.getByRole("listitem").first();
  await expect(deletion).toContainText("Deleted the document “operations”");
  await expect(deletion).toContainText(testUser("orgAdmin").email);
  await expect(events).not.toContainText("Opened the organization");

  await choose(owner, "Kind of event", "Invitations");
  await expect(events).toContainText(`Invited ${testUser("member").email} as member`);
  await expect(events).not.toContainText("Deleted the document");

  await expect(owner).toHaveURL(/kind=invitations/);
  await owner.reload();
  await expect(owner.getByRole("combobox", { name: "Kind of event" })).toHaveText("Invitations");
  await expect(events).not.toContainText("Deleted the document");

  await choose(owner, "Kind of event", "Super admin visits");
  await expect(events).toContainText("Opened the organization");

  await choose(owner, "Kind of event", "All changes");
  await choose(owner, "Organization", "Default");
  await expect(events.or(owner.getByText("Nothing here yet."))).not.toContainText("operations”");
});

test("the super admin sees what each organization used", async ({ browser }) => {
  const owner = await open(browser, "owner", "/admin");
  await owner.getByRole("link", { name: "Usage", exact: true }).click();
  await expect(owner).toHaveURL("/admin/usage");
  const acme = owner.getByRole("row").filter({ hasText: "Acme Ünited!" });
  // It has asked questions and processed documents, so something was spent.
  await expect(acme.getByRole("cell").last()).toContainText("$");
  await expect(acme.getByRole("cell").nth(3)).not.toHaveText("0");
  await expect(owner.getByText("On the free tier you are not charged")).toBeVisible();

  const admin = await open(browser, "orgAdmin", "/admin/usage");
  await expect(admin.getByText("Only the super admin can open this page")).toBeVisible();
});

test("only the super admin can open the audit log", async ({ browser }) => {
  const page = await open(browser, "orgAdmin", "/admin/audit-log");
  await expect(page.getByText("Only the super admin can open this page")).toBeVisible();
});
