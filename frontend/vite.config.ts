import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwind from "@tailwindcss/vite";
import { VitePWA } from "vite-plugin-pwa";
export default defineConfig({
  server: {
    proxy: {
      "/api": {
        target: process.env.API_TARGET || "http://127.0.0.1:8000",
        ws: true,
      },
    },
  },
  plugins: [
    react(),
    tailwind(),
    VitePWA({
      workbox: {
        navigateFallbackDenylist: [/^\/api/],
        globPatterns: ["**/*.{js,css,html,svg,png,woff2}"],
      },
      manifest: {
        name: "Vuta Download Manager",
        short_name: "Vuta",
        start_url: "/",
        display: "standalone",
        background_color: "#fafafa",
        theme_color: "#10b981",
        share_target: {
          action: "/",
          method: "GET",
          params: { text: "text", url: "url" },
        },
        icons: [192, 512].map((s) => ({
          src: "/" + s + ".png",
          sizes: s + "x" + s,
          type: "image/png",
          purpose: s === 512 ? "any maskable" : "any",
        })),
      },
    }),
  ],
});
