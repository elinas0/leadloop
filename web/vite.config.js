import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// In development, requests to the API paths go to the FastAPI server
// (start it with `leadloop serve`). In tests, Vitest uses jsdom.
const API_TARGET = process.env.LEADLOOP_API || "http://127.0.0.1:8000";

const apiPaths = ["/health", "/summary", "/leads", "/send", "/calls"];

const proxy = Object.fromEntries(
  apiPaths.map((path) => [path, { target: API_TARGET, changeOrigin: true }])
);

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy,
  },
  test: {
    environment: "jsdom",
    setupFiles: "./src/test/setup.js",
  },
});
