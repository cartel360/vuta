import { test, expect } from "@playwright/test";
import { readFile } from "node:fs/promises";
import { createHash } from "node:crypto";
test("inspect, pause, resume and save via FastAPI and Celery", async ({
  page,
  request,
}) => {
  test.setTimeout(70000);
  await page.goto("/");
  await expect(page.getByText("No downloads yet")).toBeVisible();
  await page.getByLabel("Media URL").fill("https://media.example/test.mp4");
  await page.getByRole("button", { name: "Get Media" }).click();
  await expect(page.getByText("test.mp4")).toBeVisible({ timeout: 12000 });
  await page.getByRole("button", { name: "Download", exact: true }).click();
  await expect(page.locator(".state")).toContainText("/s", { timeout: 12000 });
  await page.getByRole("button", { name: "Pause", exact: true }).click();
  await expect(page.locator(".state")).toContainText("paused", {
    timeout: 10000,
  });
  await page.reload();
  await page.getByRole("button", { name: "Resume", exact: true }).click();
  await expect(page.getByText("Ready to save", { exact: true })).toBeVisible({
    timeout: 30000,
  });
  const save = page.waitForEvent("download");
  await page.getByRole("button", { name: "Save to device" }).click();
  expect((await save).suggestedFilename()).toBe("test - Vuta.mp4");
  const payload = await readFile(await (await save).path());
  const expected = await (await request.get("/api/test-checksum")).json();
  expect(createHash("sha256").update(payload).digest("hex")).toBe(
    expected.sha256,
  );
});
