import { defineConfig, type Plugin } from "vite";
import react from "@vitejs/plugin-react";

// `npm run dev` only: load the dev server's mock Telegram bridge (signed test launch data)
// instead of telegram.org. Production builds always reference the official script.
const devTelegramMock: Plugin = {
  name: "repostkit-dev-telegram-mock",
  apply: "serve",
  transformIndexHtml: (html) =>
    html.replace(/<script src="https:\/\/telegram\.org\/js\/telegram-web-app\.js[^"]*"><\/script>/, '<script src="/dev/telegram-mock.js"></script>'),
};

const DEV_API = "http://127.0.0.1:8090";

// The compiled Mini App is served by the Python application (app/web/server.py).
// `base: "./"` keeps every URL relative, so it also works behind a path-prefixed proxy.
export default defineConfig({
  base: "./",
  plugins: [react(), devTelegramMock],
  build: {
    outDir: "../app/web/static",
    emptyOutDir: true,
    target: "es2020",
    cssCodeSplit: true,
    assetsInlineLimit: 0,
    rollupOptions: {
      output: {
        manualChunks: {
          vendor: ["react", "react-dom", "@tanstack/react-query"],
        },
      },
    },
  },
  server: {
    // Local development: run `python -m app devserver --port 8090` and `npm run dev`.
    // The proxy presents requests as same-origin to the dev server (its Origin check applies).
    proxy: Object.fromEntries(
      ["/api", "/dev"].map((path) => [
        path,
        {
          target: DEV_API,
          changeOrigin: true,
          configure: (proxy: { on(e: "proxyReq", fn: (req: { setHeader(k: string, v: string): void }) => void): void }) =>
            proxy.on("proxyReq", (req) => req.setHeader("origin", DEV_API)),
        },
      ]),
    ),
  },
});
