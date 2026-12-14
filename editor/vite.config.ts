import { readFileSync, readdirSync } from "node:fs";
import { fileURLToPath } from "node:url";
import type { Plugin } from "vite";
import { defineConfig } from "vitest/config";
import { SITE_FILES, editorForward } from "./src/site/routes";
import { buildHelp } from "./src/help/build";

// start.py sets KERF_SERVER_URL for `npm run dev` so the dev server forwards /api to the Kerf Server (no CORS, no address to type).
const serverUrl = process.env.KERF_SERVER_URL;
const page = (p: string) => fileURLToPath(new URL(p, import.meta.url));

/** The public website (site/*.html) shares one sign-in panel: `<!-- include panel.html -->` pulls in site/partials/panel.html. */
const siteIncludes = (): Plugin => ({
  name: "kerf-site-includes",
  transformIndexHtml: {
    order: "pre",
    handler: (html) => html.replace(/<!-- include ([a-z-]+\.html) -->/g, (_m, f: string) => readFileSync(page(`./site/partials/${f}`), "utf8")),
  },
});

/** `npm run dev` answers the same addresses as the Kerf Server (src/site/routes.ts): / (or the Editor for its old queries), /pricing, /sign-in, /register, /editor/. */
const siteRoutes = (): Plugin => ({
  name: "kerf-site-routes",
  configureServer(server) {
    server.middlewares.use((req, res, next) => {
      const [path = "/", query = ""] = (req.url ?? "/").split("?", 2);
      if (path === "/") {
        const to = editorForward(query);
        if (to) { res.statusCode = 302; res.setHeader("Location", to); res.end(); return; }
      }
      if (path === "/editor") { res.statusCode = 301; res.setHeader("Location", `/editor/${query ? `?${query}` : ""}`); res.end(); return; }
      const file = SITE_FILES[path];
      if (file) req.url = `/${file}${query ? `?${query}` : ""}`;
      next();
    });
  },
});

/** The public help pages at /docs/ (src/help/build.ts): Markdown in help/pages/, screenshots in help/img/. Built into dist/docs/ and
 * served from memory by `npm run dev`. The Kerf Server needs no route for them: its static mount serves dist/docs/. */
const helpFiles = (): Record<string, string> => {
  const dir = page("./help/pages/");
  const sources = Object.fromEntries(readdirSync(dir).filter((f) => f.endsWith(".md")).map((f) => [f.slice(0, -3), readFileSync(dir + f, "utf8")]));
  return buildHelp(sources, readFileSync(page("./help/help.css"), "utf8"));
};
const helpImages = (): string[] => readdirSync(page("./help/img/")).filter((f) => f.endsWith(".png"));
const TYPES: Record<string, string> = { html: "text/html", md: "text/markdown", txt: "text/plain", json: "application/json", svg: "image/svg+xml", css: "text/css", png: "image/png" };
const help = (): Plugin => ({
  name: "kerf-help",
  configureServer(server) {
    server.middlewares.use((req, res, next) => {
      const path = (req.url ?? "/").split("?")[0]!;
      if (path === "/docs") { res.statusCode = 301; res.setHeader("Location", "/docs/"); res.end(); return; }
      if (!path.startsWith("/docs/")) return next();
      const rel = path.slice(1).endsWith("/") ? `${path.slice(1)}index.html` : path.slice(1);
      const img = /^docs\/img\/([\w-]+\.png)$/.exec(rel);
      const body = img ? readFileSync(page(`./help/img/${img[1]}`)) : helpFiles()[rel];
      if (body === undefined) return next();
      const type = TYPES[rel.split(".").pop()!] ?? "text/plain";
      res.setHeader("Content-Type", img ? type : `${type}; charset=utf-8`);
      res.end(body);
    });
  },
  generateBundle() {
    for (const [fileName, source] of Object.entries(helpFiles())) this.emitFile({ type: "asset", fileName, source });
    for (const f of helpImages()) this.emitFile({ type: "asset", fileName: `docs/img/${f}`, source: readFileSync(page(`./help/img/${f}`)) });
  },
});

export default defineConfig({
  plugins: [siteIncludes(), siteRoutes(), help()],
  // The Editor (index.html, served at /editor/), the teacher/admin site (/admin/) and the public website (site/: /, /pricing, /sign-in).
  // The help pages (/docs/) are added by the kerf-help plugin above.
  build: { rollupOptions: { input: {
    main: page("./index.html"), admin: page("./admin/index.html"),
    site: page("./site/index.html"), pricing: page("./site/pricing.html"), signin: page("./site/sign-in.html"),
  } } },
  // Machine profiles live in ../shared and are imported at build time.
  server: { fs: { allow: [".."] }, ...(serverUrl ? { proxy: { "/api": { target: serverUrl, changeOrigin: true } } } : {}) },
  test: { include: ["tests/**/*.test.ts"] },
});
