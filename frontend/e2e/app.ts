import { join } from "node:path";
import { expect, type Page } from "@playwright/test";
import { API_URL } from "./environment";

export const file = (name: string) => join(__dirname, "files", name);

/** Until the list is loaded, the page may not react to anything yet. */
export async function documentsLoaded(page: Page) {
  const main = page.getByRole("main");
  await expect(
    main.getByText("No documents yet.").or(main.getByRole("list").first()),
  ).toBeVisible();
}

export async function upload(page: Page, ...names: string[]) {
  await documentsLoaded(page);
  await page.getByLabel("Files to upload").setInputFiles(names.map(file));
}

export const row = (page: Page, title: string) =>
  page.getByRole("listitem").filter({ has: page.getByText(title, { exact: true }) });

/** Uploads files and waits until each can answer questions. */
export async function addDocuments(page: Page, slug: string, ...names: string[]) {
  await page.goto(`/t/${slug}/documents`);
  await upload(page, ...names);
  for (const name of names) {
    await expect(row(page, name.replace(/\.\w+$/, ""))).toContainText("Ready", { timeout: 40_000 });
  }
}

export async function ask(page: Page, question: string) {
  await page.waitForFunction(() => window.Clerk?.session); // the page reacts from here on
  await page.getByLabel("Your question").fill(question);
  await page.getByLabel("Your question").press("Enter");
  // Earlier questions are listed too, and may be the same. The new one comes last.
  return page.getByRole("article").filter({ hasText: question }).last();
}

/** A finished answer, as the streaming endpoint sends it. */
export const streamed = (answer: object) => ({
  headers: { "Access-Control-Allow-Origin": "*" },
  contentType: "application/x-ndjson",
  body: JSON.stringify({ type: "done", answer }) + "\n",
});

export async function deleteDocument(page: Page, title: string) {
  await page.getByRole("button", { name: `Delete ${title}` }).click();
  await page.getByRole("button", { name: "Delete document" }).click();
  // While the dialog is open, everything behind it counts as hidden.
  await expect(page.getByRole("alertdialog")).toBeHidden();
  await expect(row(page, title)).toBeHidden();
}

/** The box for confirming or choosing something. */
export const dialog = (page: Page) => page.getByRole("alertdialog");

/** Calls the API the way the page does: from the browser, with the user's own token. */
export async function callApi(page: Page, method: string, path: string, body?: object) {
  await page.waitForFunction(() => window.Clerk?.session);
  return page.evaluate(
    async ([url, method, body]) => {
      const token = await window.Clerk.session?.getToken();
      const response = await fetch(url, {
        method,
        body,
        headers: { Authorization: `Bearer ${token}`, "Content-Type": "application/json" },
      });
      return {
        status: response.status,
        body: response.status === 204 ? null : await response.json(),
      };
    },
    [API_URL + path, method, body && JSON.stringify(body)] as const,
  );
}

export async function expectNoSidewaysScroll(page: Page) {
  // The page itself never scrolls; the area around <main> does.
  const overflow = await page
    .getByRole("main")
    .evaluate(({ parentElement: area }) => area!.scrollWidth - area!.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
}
