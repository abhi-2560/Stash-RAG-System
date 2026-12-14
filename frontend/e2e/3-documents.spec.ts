import { expect, test } from "@playwright/test";
import { addDocuments, documentsLoaded, expectNoSidewaysScroll, row, upload } from "./app";
import { signedIn } from "./users";

test.describe.configure({ mode: "serial" });
test.use({ storageState: signedIn("owner") });

test("several formats at once", async ({ page }) => {
  await addDocuments(page, "default", "operations.md", "travel.html", "leave.docx");
});

test("files that can't be used are explained, and don't stop the others", async ({ page }) => {
  await page.goto("/t/default/documents");
  await documentsLoaded(page);
  await page.getByLabel("Files to upload").setInputFiles([
    { name: "run.exe", mimeType: "application/octet-stream", buffer: Buffer.from("x") },
    { name: "empty.md", mimeType: "text/markdown", buffer: Buffer.alloc(0) },
    { name: "fake.pdf", mimeType: "application/pdf", buffer: Buffer.from("not a pdf") },
    { name: "big.md", mimeType: "text/markdown", buffer: Buffer.alloc(26 * 1024 * 1024, "a") },
    { name: "blank.md", mimeType: "text/markdown", buffer: Buffer.from(" \n ") },
  ]);
  const problems = page.getByRole("alert").filter({ hasText: "run.exe" });
  await expect(problems).toContainText("Only PDF, DOCX, HTML, and Markdown files are supported.");
  await expect(problems).toContainText("The file is empty.");
  await expect(problems).toContainText("The content of this file is not valid PDF.");
  await expect(problems).toContainText("The file is larger than 25 MB.");
  // Accepted, and found to be unusable only when it was read.
  await expect(row(page, "blank")).toContainText("No text found in this file.");

  await page.getByRole("button", { name: "Dismiss the message about run.exe" }).click();
  await expect(page.getByText("run.exe")).toBeHidden();
});

test("the same file twice", async ({ page }) => {
  await page.goto("/t/default/documents");
  await expect(row(page, "operations")).toBeVisible();
  await upload(page, "operations.md");
  await expect(page.getByText("This file has already been uploaded.")).toBeVisible();
  await expect(row(page, "operations")).toHaveCount(1);
});

test("dropping a file on the page", async ({ page }) => {
  await page.goto("/t/default/documents");
  await documentsLoaded(page);
  const transfer = await page.evaluateHandle(() => {
    const data = new DataTransfer();
    data.items.add(new File(["# Dropped\n\nThe dropped file says hello."], "dropped.md"));
    return data;
  });
  await page.getByText("Drop files here").dispatchEvent("drop", { dataTransfer: transfer });
  await expect(row(page, "dropped")).toContainText("Ready");
});

test("deleting asks first", async ({ page }) => {
  await page.goto("/t/default/documents");
  await page.getByRole("button", { name: "Delete dropped" }).click();
  await page.getByRole("button", { name: "Keep document" }).click();
  await expect(row(page, "dropped")).toBeVisible();
  await page.getByRole("button", { name: "Delete dropped" }).click();
  await page.getByRole("button", { name: "Delete document" }).click();
  await expect(row(page, "dropped")).toBeHidden();
  await page.reload();
  await expect(row(page, "operations")).toBeVisible();
  await expect(row(page, "dropped")).toBeHidden();
});

test("an upload that fails on the way can be repeated", async ({ page }) => {
  await page.goto("/t/default/documents");
  await page.route("**/tenants/default/documents", (route) =>
    route.request().method() === "POST" ? route.abort() : route.fallback(),
  );
  await upload(page, "hostile.md");
  await expect(page.getByText("Can't reach the server.")).toBeVisible();
  await page.unrouteAll();
  await addDocuments(page, "default", "hostile.md");
});

test("fits on a phone", async ({ page }) => {
  await page.setViewportSize({ width: 360, height: 740 });
  for (const path of ["/t/default/documents", "/t/default/chat", "/admin"]) {
    await page.goto(path);
    await expect(page.getByRole("link", { name: "Admin" })).toBeVisible();
    await expect(page.getByRole("main")).toBeVisible();
    await expectNoSidewaysScroll(page);
  }
});
