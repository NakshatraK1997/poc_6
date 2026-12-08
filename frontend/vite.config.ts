/// <reference types="vitest/config" />
import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

// Dev only: forward /api to the backend so the browser stays same-origin (no CORS setup needed locally).
// The target comes from VITE_DEV_API_TARGET; nothing environment-specific is hardcoded.
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), "VITE_");
  const target = env.VITE_DEV_API_TARGET;
  return {
    plugins: [react(), tailwindcss()],
    server: target ? { proxy: { "/api": { target, changeOrigin: true } } } : {},
    test: { environment: "jsdom", globals: true, setupFiles: ["./src/test/setup.ts"], css: false, testTimeout: 20000 },
  };
});
