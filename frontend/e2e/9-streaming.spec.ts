import { expect, test } from "@playwright/test";
import { addDocuments, ask, deleteDocument } from "./app";
import { signedIn, testUser } from "./users";

// Uses the organization from 2-roles. The fake Gemini answers a question with the word
// "everything" sentence by sentence, with pauses.
const SLUG = "acme-united";
const ALL = "Tell me everything on backups";

test("answers appear as they are written, can be stopped, and can be rated", async ({
  browser,
}) => {
  test.setTimeout(120_000);
  const admin = await (await browser.newContext({ storageState: signedIn("orgAdmin") })).newPage();
  await addDocuments(admin, SLUG, "operations.md");
  const page = await (await browser.newContext({ storageState: signedIn("member") })).newPage();
  await page.goto(`/t/${SLUG}/chat?q=x`); // a new chat
  await expect(page.getByLabel("Your question")).toHaveValue("x");

  await test.step("the first sentence is there, with its source, before the last", async () => {
    const answer = await ask(page, ALL);
    const markers = answer.getByRole("button", { name: "Source 1: operations" });
    await expect(markers).toHaveCount(1);
    await expect(page.getByRole("button", { name: "Stop" })).toBeVisible();
    await expect(answer.getByRole("button", { name: "This answer helped" })).toHaveCount(0);
    await expect(markers).toHaveCount(3);
    await expect(answer.getByRole("button", { name: "This answer helped" })).toBeVisible();
  });

  await test.step("stopping keeps what was shown, and saves nothing", async () => {
    const answer = await ask(page, `${ALL} again`);
    await expect(answer).toContainText("02:00 UTC");
    await page.getByRole("button", { name: "Stop" }).click();
    await expect(answer).toContainText("You stopped this question.");
    await expect(answer).toContainText("02:00 UTC");
    await page.reload();
    await expect(page.getByRole("article")).toHaveCount(1);
  });

  const down = page.getByRole("button", { name: "This answer didn't help" });
  await test.step("a rating is remembered, and can be taken back", async () => {
    const up = page.getByRole("button", { name: "This answer helped" });
    await up.click();
    await expect(up).toHaveAttribute("aria-pressed", "true");
    await page.reload();
    await expect(up).toHaveAttribute("aria-pressed", "true");
    await up.click();
    await expect(up).toHaveAttribute("aria-pressed", "false");
  });

  await test.step("a bad answer can be explained", async () => {
    await down.click();
    await expect(page.getByText("Org admins can now see this answer in Insights.")).toBeVisible();
    await page.getByLabel("What was wrong with it?").fill("It is 90 days now");
    await page.getByRole("button", { name: "Send comment" }).click();
    await expect(page.getByText("Your comment was sent")).toBeVisible();
    await expect(down).toHaveAttribute("aria-pressed", "true");
  });

  await test.step("and the org admin sees it", async () => {
    await admin.goto(`/t/${SLUG}/insights`);
    await admin.getByRole("button", { name: /^Not helpful/ }).click();
    await expect(admin).toHaveURL(/show=not_helpful/);
    const questions = admin.getByRole("list", { name: "Questions" });
    await expect(questions.getByRole("listitem").first()).toContainText(testUser("member").email);
    await expect(questions).toContainText("It is 90 days now");
    await expect(questions.getByText("02:00 UTC")).toBeHidden();
    await questions.getByText("Show the answer").click();
    await expect(questions.getByText("02:00 UTC")).toBeVisible();
  });

  await admin.goto(`/t/${SLUG}/documents`);
  await deleteDocument(admin, "operations");
});
