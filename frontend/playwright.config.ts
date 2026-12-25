import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "e2e",
  testIgnore: "integration.spec.ts",
  webServer: {
    command:
      "npm run build && npx vite preview --host 127.0.0.1 --port 5197 --strictPort",
    url: "http://127.0.0.1:5197",
  },
  use: {
    baseURL: "http://127.0.0.1:5197",
    channel: process.env.CHROME_CHANNEL,
  },
});
