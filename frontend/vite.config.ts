import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The compiled Mini App is served by the Python application (app/web/server.py).
// `base: "./"` keeps every URL relative, so it also works behind a path-prefixed proxy.
export default defineConfig({
  base: "./",
  plugins: [react()],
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
    proxy: {
      "/api": "http://127.0.0.1:8090",
      "/dev": "http://127.0.0.1:8090",
    },
  },
});
