import { test, expect } from "@playwright/test";
import { createHash } from "node:crypto";
import { readFile } from "node:fs/promises";
const sha = (b: Buffer) => createHash("sha256").update(b).digest("hex");
test("recover a committed partial file and export the correct bytes", async ({
  page,
}) => {
  const file = Buffer.from("authorized sample");
  const j = {
    title: "Sample",
    platform: "Direct",
    ext: "mp4",
    id: "sample",
    status: "READY",
    total_bytes: file.length,
    downloaded_bytes: file.length,
    created: 1,
  };
  await page.route("**/api/v1/downloads?*", (r) => r.fulfill({ json: [j] }));
  await page.route("**/api/v1/downloads/sample/file", async (route) => {
    expect(route.request().headers()["range"]).toBe("bytes=5-");
    expect(route.request().headers()["if-range"]).toBe('"original"');
    await route.fulfill({
      status: 206,
      headers: {
        etag: '"original"',
        "content-range": `bytes 5-${file.length - 1}/${file.length}`,
      },
      body: file.subarray(5),
    });
  });
  await page.goto("/downloads");
  await expect(page.getByText("Sample")).toBeVisible();
  await page.evaluate(async () => {
    const handle = await (
      await navigator.storage.getDirectory()
    ).getFileHandle("sample", { create: true });
    const w = await handle.createWritable();
    await w.write("autho");
    await w.close();
    const req = indexedDB.open("vuta");
    await new Promise<void>((resolve) => {
      req.onsuccess = () => {
        const tx = req.result.transaction("saves", "readwrite");
        tx.objectStore("saves").put({
          id: "sample",
          state: "TRANSFERRING",
          offset: 7,
          etag: '"original"',
        });
        tx.oncomplete = () => resolve();
      };
    });
  });
  await page.reload();
  const download = page.waitForEvent("download");
  await page.getByText("Resume save").click();
  expect((await download).suggestedFilename()).toBe("Sample - Vuta.mp4");
  expect(sha(await readFile(await (await download).path()))).toBe(sha(file));
  await expect(page.getByText("Saved in Vuta")).toBeVisible();
});
test("mobile navigation, offline indicator and persistent theme", async ({
  page,
  context,
}) => {
  await page.route("**/api/v1/downloads?*", (r) => r.fulfill({ json: [] }));
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  await expect(page.getByText("No downloads yet")).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(
    390,
  );
  await page.getByText("Settings").click();
  await page.getByLabel("Appearance").selectOption("Dark");
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "Dark");
  await context.setOffline(true);
  await expect(page.getByText(/Offline ·/)).toBeVisible();
});
test("home screenshots", async ({ page }) => {
  await page.route("**/api/v1/downloads?*", (route) =>
    route.fulfill({ json: [] }),
  );
  await page.route("**/api/v1/platforms", (route) =>
    route.fulfill({
      json: { enabled: ["YouTube", "X", "TikTok"], direct: ["media.example"] },
    }),
  );
  await page.goto("/");
  await expect(page.getByText("No downloads yet")).toBeVisible();
  await page.evaluate(() => document.fonts.ready);
  for (const [width, height] of [
    [1366, 900],
    [390, 844],
  ]) {
    await page.setViewportSize({ width, height });
    await page.screenshot({
      path: "test-results/home-" + width + ".png",
      fullPage: true,
    });
  }
});
test("offline navigation after shell installation", async ({
  page,
  context,
}) => {
  await page.route("**/api/v1/downloads?*", (r) =>
    r.fulfill({
      json: [
        {
          id: "offline",
          title: "Saved metadata",
          platform: "Direct",
          status: "READY",
          ext: "mp4",
          created: 1,
        },
      ],
    }),
  );
  await page.goto("/history");
  await expect(page.getByText("Saved metadata")).toBeVisible();
  await page.evaluate(async () => {
    await navigator.serviceWorker.ready;
  });
  await page.reload();
  await page.waitForFunction(() => !!navigator.serviceWorker.controller);
  await context.setOffline(true);
  await page.reload();
  await expect(page.getByText("Saved metadata")).toBeVisible();
  await expect(page.getByText(/Offline ·/)).toBeVisible();
});
test("streams a large ready file through the OPFS worker with an exact export", async ({
  page,
}) => {
  const data = Buffer.alloc(24 * 1024 * 1024 + 54193, 117);
  data.write("end", data.length - 3);
  const job = {
    id: "large",
    platform: "Direct",
    ext: "mp4",
    status: "READY",
    title: "Large fixture",
    total_bytes: data.length,
    downloaded_bytes: data.length,
    created: 5,
  };
  await page.route("**/api/v1/downloads?*", (r) => r.fulfill({ json: [job] }));
  await page.route("**/api/v1/downloads/large/file", (r) =>
    r.fulfill({ body: data, headers: { etag: '"large"' } }),
  );
  await page.goto("/downloads");
  const download = page.waitForEvent("download");
  const worker = page.waitForEvent("worker");
  await page.getByText("Save to device").click();
  expect((await worker).url()).toContain("opfs.worker");
  expect(sha(await readFile(await (await download).path()))).toBe(sha(data));
  await expect(page.getByText("Saved in Vuta")).toBeVisible();
});

for (const pause of [false, true]) {
  test(
    pause
      ? "pause cancels pending automatic save"
      : "automatically resumes a truncated save",
    async ({ page }) => {
      const data = Buffer.from("automatic recovery");
      const job = {
        id: "auto",
        title: "Recovery",
        platform: "Direct",
        ext: "mp4",
        status: "READY",
        total_bytes: data.length,
        downloaded_bytes: data.length,
        created: 1,
      };
      await page.route("**/api/v1/downloads?*", (r) =>
        r.fulfill({ json: [job] }),
      );
      let calls = 0;
      await page.route("**/api/v1/downloads/auto/file", (r) => {
        if (++calls === 1)
          return r.fulfill({
            body: data.subarray(0, 5),
            headers: { etag: '"v1"' },
          });
        expect(r.request().headers()["range"]).toBe("bytes=5-");
        expect(r.request().headers()["if-range"]).toBe('"v1"');
        return r.fulfill({
          status: 206,
          body: data.subarray(5),
          headers: {
            etag: '"v1"',
            "content-range": `bytes 5-${data.length - 1}/${data.length}`,
          },
        });
      });
      await page.goto("/downloads");
      await page.getByText("Save to device").click();
      await expect(page.getByText(/Auto-resuming/)).toBeVisible();
      if (pause) {
        await page.getByText("Pause save").click();
        await expect(page.getByText("Resume save")).toBeVisible();
        await page.evaluate(() => window.dispatchEvent(new Event("online")));
        await page.waitForTimeout(2200);
        expect(calls).toBe(1);
      } else {
        const download = await page.waitForEvent("download", { timeout: 8000 });
        expect(await readFile(await download.path())).toEqual(data);
        expect(calls).toBe(2);
      }
    },
  );
}
