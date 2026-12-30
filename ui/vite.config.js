import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// npm run dev: the API runs in Docker on port 8010
export default defineConfig({ plugins: [react()], server: { proxy: { "/api": "http://localhost:8010" } } });
