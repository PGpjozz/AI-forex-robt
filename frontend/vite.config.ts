import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// The backend runs on :8000. In development, /api/* is forwarded there.
export default defineConfig({
  plugins: [react()],
  // `npm run build` writes the production site to ../public, which Vercel serves.
  build: { outDir: "../public", emptyOutDir: true },
  server: {
    port: 5173,
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8000",
        changeOrigin: true,
        rewrite: (p) => p.replace(/^\/api/, ""),
      },
    },
  },
  preview: {
    port: 4173,
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8000",
        changeOrigin: true,
        rewrite: (p) => p.replace(/^\/api/, ""),
      },
    },
  },
});
