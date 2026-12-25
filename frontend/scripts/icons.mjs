import { writeFile } from "node:fs/promises";
import { chromium } from "@playwright/test";

const browser = await chromium.launch({ channel: process.env.CHROME_CHANNEL });
try {
  const page = await browser.newPage();
  for (const size of [192, 512]) {
    const png = await page.evaluate((size) => {
      const canvas = document.createElement("canvas");
      canvas.width = canvas.height = size;
      const ctx = canvas.getContext("2d");
      ctx.scale(size / 1000, size / 1000);
      ctx.fillStyle = "#10b981";
      ctx.fillRect(0, 0, 1000, 1000);
      ctx.strokeStyle = "#052e25";
      ctx.lineWidth = 110;
      ctx.lineCap = ctx.lineJoin = "round";
      ctx.stroke(new Path2D("M240 340 L500 710 L760 340 M500 240 V680"));
      return canvas.toDataURL("image/png").split(",")[1];
    }, size);
    await writeFile(
      new URL(`../public/${size}.png`, import.meta.url),
      Buffer.from(png, "base64"),
    );
  }
} finally {
  await browser.close();
}
