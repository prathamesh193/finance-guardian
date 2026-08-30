import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The dashboard runs on :5173 in development and proxies /api to the FastAPI
// server on :8000, so a single `npm run dev` gives the full app with live data.
// In production the API serves the built `dist/` directly, so no proxy is needed.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8000",
        changeOrigin: true,
      },
    },
  },
  build: {
    outDir: "dist",
  },
});
