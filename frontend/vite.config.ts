import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// In dev, proxy /api (HTTP + WebSocket) to a locally running backend.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 3000,
    proxy: {
      "/api": { target: "http://localhost:8000", ws: true, changeOrigin: true },
    },
  },
});
