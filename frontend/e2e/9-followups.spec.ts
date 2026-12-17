import { expect, test } from "@playwright/test";
import { addDocuments, ask, deleteDocument } from "./app";
import { signedIn } from "./users";

// Uses the organization and its org admin from 2-roles. The fake Gemini treats a message
// starting with "And" as a follow-up to the question before it.
test.use({ storageState: signedIn("orgAdmin") });

const SLUG = "acme-united";
const FIRST = "How long are backups kept?";
const COMPLETED = "Searched for: How long are backups kept? when do backups run";

test("follow-up questions, in chats that keep to themselves", async ({ page, browser }) => {
  test.setTimeout(120_000);
  await addDocuments(page, SLUG, "operations.md");
  await page.goto(`/t/${SLUG}/chat`);
  await expect(page.getByRole("main")).toHaveAttribute("aria-busy", "false");
  await expect(page.getByLabel("Your question")).toBeFocused(); // a computer: ready to type
  await expect(page.getByRole("heading", { level: 1 })).toHaveCount(1);
  const chats = page.getByRole("navigation", { name: "Your chats" });

  await test.step("a new chat: the first question is searched for as typed", async () => {
    await page.getByRole("button", { name: "New chat" }).click();
    await expect(page.getByRole("article")).toHaveCount(0);
    const answer = await ask(page, FIRST);
    await expect(answer).toContainText("35 days");
    await expect(answer).not.toContainText("Searched for");
    await expect(page).toHaveURL(/\?c=/);
  });

  await test.step("a follow-up is completed, and says how", async () => {
    const answer = await ask(page, "and when do backups run");
    await expect(answer).toContainText(COMPLETED);
    await expect(page.getByRole("article")).toHaveCount(2);
  });

  await test.step("a reload comes back to the same chat", async () => {
    await page.reload();
    await expect(page.getByRole("article")).toHaveCount(2);
    await expect(page.getByRole("article").last()).toContainText(COMPLETED);
  });

  await test.step("another chat knows nothing about this one", async () => {
    await page.getByRole("button", { name: "New chat" }).click();
    await expect(page.getByRole("article")).toHaveCount(0);
    const answer = await ask(page, "and when do backups run");
    await expect(answer).toContainText("02:00");
    await expect(answer).not.toContainText("Searched for");
  });

  await test.step("switching back shows the first chat again", async () => {
    const link = chats.getByRole("link", { name: FIRST }).first();
    await expect(link).toHaveAttribute("href", /^\?c=/); // can be opened in a new tab
    await link.click();
    await expect(page.getByRole("article").last()).toContainText(COMPLETED);
  });

  await test.step("a chat can be renamed", async () => {
    await page.getByRole("button", { name: "Rename this chat" }).click();
    await page.getByLabel("Chat name").fill("Backup questions");
    await page.getByRole("button", { name: "Save" }).click();
    await expect(chats.getByRole("link", { name: "Backup questions" })).toBeVisible();
    await page.reload();
    await expect(chats.getByRole("link", { name: "Backup questions" })).toBeVisible();
  });

  await test.step("insights say what the follow-up stood for", async () => {
    await page.getByRole("link", { name: "Insights", exact: true }).click();
    await expect(
      page.getByText("Follow-up, searched for: How long are backups kept? when do backups run"),
    ).toBeVisible();
  });

  await test.step("on a phone, chats are in a menu", async () => {
    const context = await browser.newContext({
      storageState: signedIn("orgAdmin"),
      viewport: { width: 390, height: 844 },
      isMobile: true,
      hasTouch: true,
    });
    const phone = await context.newPage();
    await phone.goto(`/t/${SLUG}/chat`);
    await expect(phone.getByRole("main")).toHaveAttribute("aria-busy", "false");
    await expect(phone.getByLabel("Your question")).not.toBeFocused(); // no keyboard popping up
    await phone.getByRole("button", { name: "Chats" }).click();
    await phone.getByRole("menuitem", { name: "Backup questions" }).click();
    await expect(phone.getByRole("article").last()).toContainText(COMPLETED);
    await context.close();
  });

  await page.goto(`/t/${SLUG}/documents`);
  await deleteDocument(page, "operations");
});
