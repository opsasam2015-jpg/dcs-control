import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      "/api": "http://localhost:8000",
      "/ws": { target: "ws://localhost:8000", ws: true },
      // Simulateur CUPPS lancé à part (python tools/cupps_sim/cupps_sim.py)
      "/cupps-sim": { target: "http://localhost:9001", rewrite: (p) => p.replace(/^\/cupps-sim/, "") || "/" },
      "/cupps": { target: "ws://localhost:9001", ws: true },
    },
  },
});
