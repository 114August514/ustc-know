import fs from "node:fs";
import path from "node:path";
import { defineConfig, type Plugin } from "vite";

const PDFJS_ROOT = path.resolve("node_modules/pdfjs-dist");
const PDFJS_DIRS = {
  cmaps: path.join(PDFJS_ROOT, "cmaps"),
  standard_fonts: path.join(PDFJS_ROOT, "standard_fonts"),
} as const;

function resolveInside(root: string, rel: string): string | null {
  const file = path.resolve(root, rel);
  const diff = path.relative(root, file);
  if (!diff || diff.startsWith("..") || path.isAbsolute(diff)) return null;
  return file;
}

/** Serve PDF.js cmaps and standard fonts from this app, in dev and in dist/assets. */
function pdfjsOfflineAssets(): Plugin {
  return {
    name: "pdfjs-offline-assets",
    configureServer(server) {
      server.middlewares.use((req, res, next) => {
        const url = (req.url || "").split("?")[0];
        const routes = [
          ["/assets/pdfjs/cmaps/", PDFJS_DIRS.cmaps],
          ["/assets/pdfjs/standard_fonts/", PDFJS_DIRS.standard_fonts],
        ] as const;
        for (const [prefix, root] of routes) {
          if (!url.startsWith(prefix)) continue;
          const file = resolveInside(root, decodeURIComponent(url.slice(prefix.length)));
          if (!file || !fs.existsSync(file) || !fs.statSync(file).isFile()) {
            res.statusCode = 404;
            res.end();
            return;
          }
          const ext = path.extname(file);
          res.setHeader(
            "Content-Type",
            ext === ".ttf" ? "font/ttf" : ext === ".otf" ? "font/otf" : "application/octet-stream",
          );
          fs.createReadStream(file).pipe(res);
          return;
        }
        next();
      });
    },
    writeBundle(options) {
      const destRoot = path.resolve(options.dir || "dist", "assets", "pdfjs");
      for (const [name, src] of Object.entries(PDFJS_DIRS)) {
        fs.cpSync(src, path.join(destRoot, name), { recursive: true });
      }
    },
  };
}

export default defineConfig({
  plugins: [pdfjsOfflineAssets()],
  server: {
    host: "127.0.0.1",
    port: 5175,
    proxy: {
      "/api": "http://127.0.0.1:18000",
    },
  },
  optimizeDeps: {
    exclude: ["pdfjs-dist"],
  },
  build: {
    outDir: "dist",
    emptyOutDir: true,
  },
});
