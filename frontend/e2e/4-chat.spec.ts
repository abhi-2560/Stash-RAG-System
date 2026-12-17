import { expect, test } from "@playwright/test";
import { ask } from "./app";
import { signedIn } from "./users";

// Uses the documents added in 3-documents.spec.ts.
test.use({ storageState: signedIn("owner") });

test.beforeEach(async ({ page }) => {
  await page.goto("/t/default/chat");
  await expect(page.getByRole("main")).toHaveAttribute("aria-busy", "false"); // history is loaded
});

test("an answer links to the passage it came from", async ({ page }) => {
  const answer = await ask(page, "How many days of paid leave do employees get?");
  await expect(answer).toContainText("Employees get 24 days of paid leave per year.");
  await expect(answer).not.toContainText("[S");
  const sources = answer.getByRole("region", { name: "Sources" });
  await expect(sources).toContainText("leave");
  await answer.getByRole("button", { name: "Source 1: leave" }).click();
  await expect(sources.getByRole("button", { name: "Show less" })).toBeVisible();
});

test("a question the documents don't cover", async ({ page }) => {
  const answer = await ask(page, "Who won the football championship?");
  await expect(answer).toContainText("I couldn't find an answer to that in your documents.");
  await expect(answer.getByRole("region", { name: "Sources" })).toBeHidden();
});

test("Enter sends, Shift+Enter starts a new line, blank questions don't go", async ({ page }) => {
  const box = page.getByLabel("Your question");
  await box.fill("   ");
  await expect(page.getByRole("button", { name: "Ask" })).toBeDisabled();
  await box.fill("How long are");
  await box.press("Shift+Enter");
  await box.pressSequentially("backups kept?");
  const before = await page.getByRole("article").count();
  await box.press("Enter");
  await expect(page.getByRole("article")).toHaveCount(before + 1);
  await expect(page.getByRole("article").last()).toContainText("35 days");
  await expect(box).toHaveValue("");
});

test("content from a document can't load or run anything", async ({ page }) => {
  const outside: string[] = [];
  page.on("request", (request) => {
    if (request.url().includes("evil.example")) outside.push(request.url());
  });
  const answer = await ask(page, "What is the visitor parking code?");
  await expect(answer).toContainText("4711");
  await answer.getByRole("button", { name: "Show passage" }).first().click();
  await expect(answer.locator("img, script, a")).toHaveCount(0);
  expect(await page.evaluate(() => "hacked" in window)).toBe(false);
  expect(outside).toEqual([]);
});

test("a failed question can be tried again", async ({ page }) => {
  await page.route("**/query/stream", (route) =>
    route.fulfill({
      status: 503,
      headers: { "Access-Control-Allow-Origin": "*" },
      json: { detail: "The AI service is busy. Try again in a minute." },
    }),
  );
  const answer = await ask(page, "How long are backups kept?");
  await expect(answer).toContainText("The AI service is busy.");
  await page.unrouteAll();
  await answer.getByRole("button", { name: "Try again" }).click();
  await expect(answer).toContainText("35 days");
});
