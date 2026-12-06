import { defineConfig } from "vite";

export default defineConfig({
  server: {
    host: "127.0.0.1",
    port: 5175,
    proxy: {
      "/api": "http://127.0.0.1:18000",
    },
  },
  build: {
    outDir: "dist",
    emptyOutDir: true,
  },
});
