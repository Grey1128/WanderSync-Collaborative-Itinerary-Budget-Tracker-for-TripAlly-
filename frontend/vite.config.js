import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { VitePWA } from "vite-plugin-pwa";

export default defineConfig({
  plugins: [
    react(),
    VitePWA({
      registerType: "autoUpdate",
      includeAssets: ["icon.svg"],
      manifest: {
        name: "WanderSync",
        short_name: "WanderSync",
        description: "Shared itineraries and fair expense splitting for group trips",
        theme_color: "#1c2b39",
        background_color: "#e8f0f2",
        display: "standalone",
        start_url: "/",
        icons: [{ src: "icon.svg", sizes: "any", type: "image/svg+xml", purpose: "any" }],
      },
      workbox: {
        navigateFallback: "/index.html",
        navigateFallbackDenylist: [/^\/api\//],
        // App shell is precached; API GETs fall back to the last good response offline
        runtimeCaching: [
          { urlPattern: ({ url }) => url.pathname.startsWith("/api/") && !url.pathname.includes("/report"),
            handler: "NetworkFirst", method: "GET",
            options: { cacheName: "api", networkTimeoutSeconds: 3, expiration: { maxEntries: 100 } } },
        ],
      },
    }),
  ],
  server: { proxy: { "/api": "http://localhost:8000" } },
  preview: { proxy: { "/api": "http://localhost:8000" } },
});
