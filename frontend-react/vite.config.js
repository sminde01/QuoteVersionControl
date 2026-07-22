import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// `base` is applied to `vite build` only, so `npm run dev` (localhost:3000)
// is unaffected. It must match the nginx location + FastAPI --root-path
// (/quote_vault). It also feeds import.meta.env.BASE_URL, which api.js uses
// for the API base and main.jsx uses for the router basename.
export default defineConfig(({ command }) => ({
  plugins: [react()],
  base: command === "build" ? "/quote_vault/" : "/",
  server: {
    port: 3000,
  },
}));
