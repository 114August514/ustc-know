import { defineConfig } from "vite"
import react from "@vitejs/plugin-react"

const proxy = { "/api": "http://127.0.0.1:8000", "/healthz": "http://127.0.0.1:8000" }
export default defineConfig({
  plugins: [react()],
  server: { host: "127.0.0.1", port: 5175, strictPort: true, proxy },
  preview: { host: "127.0.0.1", proxy },
  optimizeDeps: { exclude: ["pdfjs-dist"] },
  build: { rollupOptions: { output: { manualChunks: {
    navigation: ["@tanstack/react-query", "@tanstack/react-router"],
  } } } },
})
