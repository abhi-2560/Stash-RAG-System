import { expect, test, type Page } from "@playwright/test";
import { expectNoSidewaysScroll, streamed } from "./app";
import { API_URL } from "./environment";
import { signedIn } from "./users";

// Replies are faked, so these need nothing from the earlier files.
test.use({ storageState: signedIn("owner") });

const PHONE = { width: 390, height: 844 };
const LONG_TITLE =
  "Q3_2026_consolidated_financial_statements_final_v7_reviewed_by_the_audit_committee_and_signed";
const headers = { "Access-Control-Allow-Origin": "*" };

/** Asks a question that gets a long answer citing six long passages. */
async function longAnswer(page: Page) {
  const numbers = [1, 2, 3, 4, 5, 6];
  await page.route("**/query/stream", (route) =>
    route.request().method() !== "POST"
      ? route.fallback()
      : route.fulfill(
          streamed({
            id: crypto.randomUUID(),
            answered: true,
            latencyMs: 1,
            answer: [...numbers, ...numbers]
              .map((n) => `Backups are kept for 35 days and are then removed for good [S${n}].`)
              .join("\n\n"),
            citations: numbers.map((n) => ({
              marker: `S${n}`,
              documentId: crypto.randomUUID(),
              docTitle: n === 2 ? LONG_TITLE : `document ${n}`,
              page: n,
              snippet: "Backups are kept for 35 days and are then removed. ".repeat(20),
            })),
          }),
        ),
  );
  await page.route("**/queries?*", (route) => route.fulfill({ headers, json: [] }));
  await page.goto("/t/default/chat");
  await page.waitForFunction(() => window.Clerk?.session);
  await page.getByLabel("Your question").fill("How long are backups kept?");
  await page.getByLabel("Your question").press("Enter");
  await expect(page.getByRole("region", { name: "Sources" })).toBeVisible();
}

test("keyboard users can skip past the sidebar", async ({ page }) => {
  await page.goto("/admin");
  await expect(page.getByRole("heading", { level: 1, name: "Dashboard" })).toBeVisible();
  const skip = page.getByRole("link", { name: "Skip to content" });
  await skip.focus();
  await expect(skip).toBeInViewport();
  await skip.press("Enter");
  await expect(page.locator("#content")).toBeFocused();
});

test("only ?new opens the new organization form", async ({ page }) => {
  await page.goto("/admin/organizations?from=news");
  await expect(page.getByRole("button", { name: "New organization" })).toBeVisible();
  await expect(page.getByLabel("Organization name")).toHaveCount(0);
  await page.goto("/admin/organizations?new");
  await expect(page.getByLabel("Organization name")).toBeVisible();
});

test("a question typed while the page loads is kept", async ({ page }) => {
  let release = () => {};
  const held = new Promise<void>((resolve) => (release = resolve));
  // React as well as Clerk, so the typing always happens before the page is interactive.
  await page.route(/\/_next\/static\/.*\.js|clerk.*\.js/, async (route) => {
    await held;
    await route.continue();
  });
  await page.goto("/t/default/chat", { waitUntil: "commit" });
  const box = page.getByLabel("Your question");
  await box.fill("How long are backups kept?");
  expect(await page.evaluate(() => !!window.Clerk?.session)).toBe(false);
  release();
  await page.waitForFunction(() => window.Clerk?.session);
  await page.waitForTimeout(500); // what used to empty the box came just after this
  await expect(box).toHaveValue("How long are backups kept?");
});

for (const [device, viewport] of [
  ["a computer", { width: 1280, height: 720 }],
  ["a phone", PHONE],
] as const) {
  test(`deleting a document with a long name on ${device}`, async ({ page }) => {
    await page.setViewportSize(viewport);
    await page.route(`${API_URL}/tenants/default/documents`, (route) =>
      route.request().method() !== "GET"
        ? route.fallback()
        : route.fulfill({
            headers,
            json: [
              {
                id: crypto.randomUUID(),
                title: LONG_TITLE,
                docType: "pdf",
                status: "ready",
                error: null,
                chunkCount: 1,
                replaceOlder: false,
                createdAt: new Date().toISOString(),
              },
            ],
          }),
    );
    await page.goto("/t/default/documents");
    await page.getByRole("button", { name: `Delete ${LONG_TITLE}` }).click();
    const dialog = page.getByRole("alertdialog");
    await expect(dialog).toBeVisible();
    expect(await dialog.evaluate((e) => e.scrollWidth - e.clientWidth)).toBeLessThanOrEqual(0);
    await expect(page.getByRole("button", { name: "Delete document" })).toBeInViewport({
      ratio: 1,
    });
  });

  test(`a citation shows its whole passage on ${device}`, async ({ page }) => {
    await page.setViewportSize(viewport);
    await longAnswer(page);
    const marker = page.getByRole("button", { name: "Source 6: document 6" }).last();
    await marker.click();
    await expect(marker).toBeFocused();

    const source = page.getByRole("listitem").filter({ hasText: "Show less" });
    const passage = (await source.boundingBox())!;
    const form = (await page.locator("form").boundingBox())!;
    const area = (await page.getByRole("main").locator("..").boundingBox())!;
    expect(passage.y).toBeGreaterThanOrEqual(area.y);
    expect(passage.y + passage.height).toBeLessThanOrEqual(form.y);

    await page.getByRole("button", { name: "Back to answer" }).click();
    await expect(marker).toBeInViewport({ ratio: 1 });
    await expect(marker).toBeFocused();
  });
}

test("an answer citing a long file name fits on a phone", async ({ page }) => {
  await page.setViewportSize(PHONE);
  await longAnswer(page);
  await expectNoSidewaysScroll(page);
});
