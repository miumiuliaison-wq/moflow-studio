import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import tailwindcss from "@tailwindcss/vite";

const backend = "http://127.0.0.1:7861";
export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: { port: 5178, strictPort: true, proxy: {
    "/api": backend, "/mcp": backend,
    "/atelier-session": { target: backend, rewrite: () => "/" },
  }},
  build: { outDir: "dist" },
});

