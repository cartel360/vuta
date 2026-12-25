import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "e2e",
  testMatch: "integration.spec.ts",
  webServer: [
    {
      command: "cd ../backend && .venv/bin/python -m tests.browser_server",
      url: "http://127.0.0.1:8197/api/v1/health",
    },
    {
      command:
        "npm run build && npx vite preview --host 127.0.0.1 --port 5197 --strictPort",
      url: "http://127.0.0.1:5197",
      env: { API_TARGET: "http://127.0.0.1:8197" },
    },
  ],
  use: {
    baseURL: "http://127.0.0.1:5197",
    channel: process.env.CHROME_CHANNEL,
  },
});
