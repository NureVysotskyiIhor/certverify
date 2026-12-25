import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// Запити до API йдуть через той самий сайт: у розробці їх передає Vite, у контейнері – nginx
export default defineConfig({
  plugins: [react()],
  server: { proxy: { "/api": { target: "http://127.0.0.1:8000", rewrite: (path) => path.replace(/^\/api/, "") } } },
});
