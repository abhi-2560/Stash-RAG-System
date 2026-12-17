import { expect, test, type Page } from "@playwright/test";
import { ask, callApi, dialog, documentsLoaded, row, streamed } from "./app";
import { API_URL } from "./environment";
import { signedIn, testUser } from "./users";

// Runs in an organization of its own, created first and suspended last.
test.describe.configure({ mode: "serial" });
test.use({ storageState: signedIn("owner") });

const SLUG = "workflows";
const DOCUMENTS = `/t/${SLUG}/documents`;
const headers = { "Access-Control-Allow-Origin": "*" };

const md = (name: string, text: string) => ({
  name,
  mimeType: "text/markdown",
  buffer: Buffer.from(text),
});

async function upload(page: Page, ...files: ReturnType<typeof md>[]) {
  await documentsLoaded(page);
  await page.getByLabel("Files to upload").setInputFiles(files);
}

const uploadAccepted = (page: Page) =>
  page.waitForResponse((r) => r.request().method() === "POST" && r.status() === 202);

/** The new version is ready and the old one is gone. */
async function onlyReady(page: Page, title: string) {
  await expect(async () => {
    await expect(row(page, title)).toHaveCount(1, { timeout: 100 });
    await expect(row(page, title)).toContainText("Ready", { timeout: 100 });
  }).toPass({ timeout: 40_000 });
}

test("creating an organization, and inviting someone who never comes", async ({ page }) => {
  await page.goto("/admin/organizations");
  await page.getByRole("button", { name: "New organization" }).click();
  await page.getByLabel("Organization name").fill("Workflows");
  await page.getByRole("button", { name: "Create organization" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Workflows" })).toBeVisible();
  await page.getByRole("link", { name: "Invite people" }).click();

  const email = "raglab-e2e-nobody+clerk_test@example.com";
  const invitations = page.getByRole("region", { name: "Invitations" });
  await page.getByLabel("Email to invite").fill(email);
  await page.getByRole("button", { name: "Invite", exact: true }).click();
  // Clerk never delivers mail to +clerk_test addresses, but does create the invitation.
  await expect(page.getByText(`Invitation email sent to ${email}.`)).toBeVisible();
  await expect(invitations.getByRole("listitem")).toContainText(email);
  const cancel = page.getByRole("button", { name: `Cancel the invitation for ${email}` });
  await cancel.click();
  await dialog(page).getByRole("button", { name: "Keep invitation" }).click();
  await expect(dialog(page)).toBeHidden();
  await expect(invitations.getByRole("listitem")).toContainText(email);
  await cancel.click();
  await dialog(page).getByRole("button", { name: "Cancel invitation" }).click();
  await expect(dialog(page)).toBeHidden();
  await expect(invitations.getByRole("listitem")).toHaveCount(0);

  await page.getByLabel("Email to invite").fill(testUser("member").email);
  await page.getByRole("button", { name: "Invite", exact: true }).click();
  await expect(page.getByText("This person already has an account.")).toBeVisible();
});

test("suspending asks first", async ({ page }) => {
  await page.goto(`/admin/organizations/${SLUG}`);
  await page.getByRole("button", { name: "Suspend Workflows" }).click();
  await dialog(page).getByRole("button", { name: "Keep it active" }).click();
  await expect(dialog(page)).toBeHidden();
  await expect(page.getByRole("button", { name: "Suspend Workflows" })).toBeVisible();
});

test("asking waits for something to search", async ({ page }) => {
  await page.goto(`/t/${SLUG}/chat`);
  await expect(page.getByText("There is nothing to search yet.")).toBeVisible();
  await page.getByLabel("Your question").fill("How long are backups kept?");
  await expect(page.getByRole("button", { name: "Ask" })).toBeDisabled();
  await page.getByLabel("Your question").press("Enter");
  await expect(page.getByRole("article")).toHaveCount(0);

  await page.getByRole("link", { name: "Add a document" }).click();
  await upload(page, md("rules.md", "# Rules\n\nBackups are kept for 35 days."));
  await expect(row(page, "rules")).toContainText("Ready", { timeout: 40_000 });
  await page.getByRole("link", { name: "Ask", exact: true }).click();
  await expect(page.getByLabel("Your question")).toHaveValue("How long are backups kept?");
  await page.getByRole("button", { name: "Ask" }).click();
  await expect(page.getByRole("article")).toContainText("35 days");
});

test("answers are still there after a reload, with more on request", async ({ page }) => {
  await page.goto(`/t/${SLUG}/chat`);
  await expect(page.getByRole("article")).toContainText("35 days");
  const { body: chats } = await callApi(page, "GET", `/tenants/${SLUG}/conversations`);
  const conversationId = chats[0].id;
  for (let n = 1; n <= 11; n++) {
    const question = `Backups kept ${n}?`;
    await callApi(page, "POST", `/tenants/${SLUG}/query`, { question, conversationId });
  }
  await page.reload();
  await expect(page.getByRole("article")).toHaveCount(10);
  await expect(page.getByRole("heading", { name: "Backups kept 11?" })).toBeInViewport();

  const oldest = page.getByRole("heading", { name: "Backups kept 2?" });
  await oldest.scrollIntoViewIfNeeded();
  await page.getByRole("button", { name: "Show earlier questions" }).click();
  await expect(page.getByRole("article")).toHaveCount(12);
  await expect(oldest).toBeInViewport(); // what was being read didn't move away
  await expect(page.getByRole("button", { name: "Show earlier questions" })).toBeHidden();
});

test("a question can be stopped and asked again", async ({ page }) => {
  await page.goto(`/t/${SLUG}/chat`);
  await expect(page.getByRole("article").first()).toBeVisible();
  let release = () => {};
  const held = new Promise<void>((resolve) => (release = resolve));
  await page.route("**/query/stream", async (route) => {
    await held;
    await route.continue().catch(() => {}); // it was stopped
  });
  const answer = await ask(page, "How long does it take?");
  await page.getByRole("button", { name: "Stop" }).click();
  await expect(answer).toContainText("You stopped this question.");
  release();
  await page.unrouteAll();
  await page.getByLabel("Your question").fill("Another one"); // not blocked by the first
  await expect(page.getByRole("button", { name: "Ask" })).toBeEnabled();
  await answer.getByRole("button", { name: "Try again" }).click();
  await expect(answer).not.toContainText("stopped");
});

test("a session that ended offers to sign in", async ({ page }) => {
  await page.route("**/query/stream", (route) =>
    route.request().method() !== "POST"
      ? route.fallback()
      : route.fulfill({ status: 401, headers, json: { detail: "not signed in" } }),
  );
  await page.goto(`/t/${SLUG}/chat`);
  const answer = await ask(page, "Am I still here?");
  await expect(answer.getByRole("link", { name: "Sign in" })).toHaveAttribute(
    "href",
    `/sign-in?redirect_url=${encodeURIComponent(`/t/${SLUG}/chat`)}`,
  );
});

test("tables and formatting are shown as such, safely", async ({ page }) => {
  const table = "| Region | Kept |\n|---|---|\n| EMEA | **35 days** |";
  await page.route("**/queries?*", (route) => route.fulfill({ headers, json: [] }));
  await page.route("**/query/stream", (route) =>
    route.request().method() !== "POST"
      ? route.fallback()
      : route.fulfill(
          streamed({
            id: crypto.randomUUID(),
            answered: true,
            latencyMs: 1,
            answer: `${table.replace("days**", "days** [S1]")}\n\nIt takes ~5 to ~10 minutes [S1].`,
            citations: [
              {
                marker: "S1",
                documentId: crypto.randomUUID(),
                docTitle: "gone",
                page: null,
                snippet: `| APAC | 30 days |\n| AMER | 20 days |\n\nSee [this](https://evil.example) ![x](https://evil.example/x.png) <img src="https://evil.example/y.png">`,
              },
            ],
          }),
        ),
  );
  await page.goto(`/t/${SLUG}/chat`);
  const answer = await ask(page, "How long per region?");
  await expect(answer.getByRole("cell", { name: "35 days" })).toBeVisible();
  await expect(answer).toContainText("~5 to ~10 minutes");

  const sources = answer.getByRole("region", { name: "Sources" });
  await expect(sources).toContainText("APAC · 30 days");
  await expect(sources).toContainText("This document has been deleted");
  await sources.getByRole("button", { name: "Show passage" }).click();
  await expect(sources.getByRole("cell", { name: "20 days" })).toBeVisible(); // lost its header
  await expect(sources.locator("thead")).toBeHidden();
  await expect(answer.locator("img, a, script, del")).toHaveCount(0);
});

test("opening the original file", async ({ page, context }) => {
  await page.goto(DOCUMENTS);
  const opened = context.waitForEvent("page");
  await page.getByRole("button", { name: "Open rules" }).click();
  await expect((await opened).locator("body")).toContainText("Backups are kept for 35 days.");

  // HTML could run scripts as this app, so it's only ever saved.
  await upload(page, { ...md("page.html", "<p>Hello there</p>"), mimeType: "text/html" });
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Download page" }).click();
  expect((await download).suggestedFilename()).toBe("page.html");
});

test("a new version can replace the old one", async ({ page }) => {
  await page.goto(DOCUMENTS);
  const update = md("rules.md", "# Rules\n\nBackups are kept for 90 days.");
  await upload(page, update);
  await dialog(page).getByRole("button", { name: "Don't upload" }).click();
  await expect(dialog(page)).toBeHidden();
  await expect(row(page, "rules")).toHaveCount(1);

  await upload(page, update, md("extra.md", "# Extra\n\nNothing to see."));
  // Uploaded without waiting for the choice. Found by text: an open dialog hides list items.
  await expect(page.getByText("extra", { exact: true })).toBeVisible();
  const accepted = uploadAccepted(page);
  await dialog(page).getByRole("button", { name: "Replace" }).click();
  await accepted;
  await onlyReady(page, "rules");
  await page.getByRole("link", { name: "Ask", exact: true }).click();
  await expect(await ask(page, "How long are backups kept now?")).toContainText("90 days");
});

test("a failed document can be retried", async ({ page }) => {
  await page.goto(DOCUMENTS);
  await upload(page, md("blank.md", " \n "));
  await expect(row(page, "blank")).toContainText("No text found");
  const retried = page.waitForResponse(/\/retry$/);
  await page.getByRole("button", { name: "Retry blank" }).click();
  expect((await retried).status()).toBe(202);
  await expect(row(page, "blank")).toContainText("No text found"); // it is still blank
  const accepted = uploadAccepted(page); // no question asked
  await upload(page, md("blank.md", "# Filled in\n\nNow it has text."));
  await accepted;
  await onlyReady(page, "blank");
});

test("files dropped anywhere during an upload are added, and leaving asks", async ({ page }) => {
  await page.goto(DOCUMENTS);
  await documentsLoaded(page);
  let release = () => {};
  const held = new Promise<void>((resolve) => (release = resolve));
  await page.route(`${API_URL}/tenants/${SLUG}/documents`, async (route) => {
    if (route.request().method() === "POST") await held;
    await route.continue();
  });
  await upload(page, md("slow.md", "# Slow\n\nFirst."));
  await expect(page.getByText("Uploading slow.md")).toBeVisible();
  const transfer = await page.evaluateHandle(() => {
    const data = new DataTransfer();
    data.items.add(new File(["# Late\n\nDropped outside the box."], "late.md"));
    return data;
  });
  await page
    .getByRole("heading", { name: "Documents" })
    .dispatchEvent("drop", { dataTransfer: transfer });
  await expect(page.getByText("Uploading slow.md and 1 more")).toBeVisible();

  const asked = page.waitForEvent("dialog");
  void page.reload().catch(() => {}); // cancelled below
  const question = await asked;
  expect(question.type()).toBe("beforeunload");
  await question.dismiss();

  release();
  await expect(row(page, "slow")).toContainText("Ready", { timeout: 40_000 });
  await expect(row(page, "late")).toContainText("Ready", { timeout: 40_000 });
  await page.reload(); // no question any more, or this would hang
  await expect(row(page, "late")).toBeVisible();
});

test("renaming and suspending an organization", async ({ page }) => {
  await page.goto(`/admin/organizations/${SLUG}`);
  await page.getByRole("button", { name: "Rename Workflows" }).click();
  await page.getByLabel("New name").fill("Renamed");
  await page.getByRole("button", { name: "Save" }).click();
  await expect(page.getByRole("heading", { name: "Renamed" })).toBeVisible();
  await expect(page.getByText(`/t/${SLUG}`)).toBeVisible(); // links keep working

  await page.getByRole("button", { name: "Suspend Renamed" }).click();
  await dialog(page).getByRole("button", { name: "Suspend organization" }).click();
  await expect(dialog(page)).toBeHidden();
  await expect(page.getByText("Suspended: its people can't use it")).toBeVisible();
  // Nothing is deleted, and the super admin can still look inside.
  await page.goto(DOCUMENTS);
  await documentsLoaded(page);
});
