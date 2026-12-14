import { existsSync, readFileSync, readdirSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { buildHelp, parsePage, sortPages } from "../src/help/build";
import { ICONS } from "../src/icons";

const dir = new URL("../help/pages/", import.meta.url);
const sources = Object.fromEntries(readdirSync(dir).filter((f) => f.endsWith(".md")).map((f) => [f.slice(0, -3), readFileSync(new URL(f, dir), "utf8")]));
const pages = sortPages(Object.entries(sources).map(([slug, text]) => parsePage(slug, text)));
const out = buildHelp(sources, "/* css */");
const editorHtml = readFileSync(new URL("../index.html", import.meta.url), "utf8");
const images = readdirSync(new URL("../help/img/", import.meta.url)).filter((f) => f.endsWith(".png"));

describe("help pages (/docs/)", () => {
  it("every page has an HTML page and its Markdown, and the front page is /docs/", () => {
    expect(out["docs/index.html"]).toContain("<h1>Kerf help</h1>");
    for (const p of pages) {
      expect(out[p.slug === "index" ? "docs/index.html" : `docs/${p.slug}/index.html`], p.slug).toBeDefined();
      expect(out[`docs/${p.slug}.md`], p.slug).toContain(`# ${p.title}`);
    }
  });

  it("has the three groups: the basic flow, one page per tool, and the special tools", () => {
    expect(pages.filter((p) => p.group === "flow").length).toBeGreaterThanOrEqual(8);
    expect(pages.filter((p) => p.group === "tools").length).toBeGreaterThan(30);
    expect(pages.filter((p) => p.group === "special").map((p) => p.slug)).toEqual(expect.arrayContaining(["box-net", "finger-joint-box"]));
  });

  it("documents every icon button in the Editor's tool palette, with the right icon", () => {
    const palette = [...editorHtml.matchAll(/<button ([^>]*)><svg class="ico"><use href="#i-([\w-]+)"\/><\/svg><\/button>/g)].map((m) => ({ attrs: m[1]!, icon: m[2]! }));
    expect(palette.length).toBeGreaterThan(40);
    const documented = pages.flatMap((p) => p.buttons);
    for (const b of palette) {
      const doc = documented.find((d) => d.icon === b.icon);
      expect(doc, `no help page for the ${b.icon} button`).toBeDefined();
      // the selector must point at this button: #id, [data-tool="x"] or [data-align="x"]
      const sel = /^#([\w-]+)$/.exec(doc!.selector);
      const attr = /^\[([\w-]+)="([\w-]+)"\]$/.exec(doc!.selector);
      const wanted = sel ? `id="${sel[1]}"` : attr ? `${attr[1]}="${attr[2]}"` : "(bad selector)";
      expect(b.attrs, `${b.icon}: selector ${doc!.selector}`).toContain(wanted);
    }
  });

  it("every link, picture and icon on a page exists", () => {
    const slugs = new Set(pages.map((p) => p.slug));
    for (const p of pages) {
      for (const m of p.body.matchAll(/\]\((\/docs\/[^)\s]*)\)/g)) {
        const url = m[1]!;
        const page = /^\/docs\/([\w-]+)\/$/.exec(url), md = /^\/docs\/([\w-]+)\.md$/.exec(url), img = /^\/docs\/img\/([\w-]+\.png)$/.exec(url), icon = /^\/docs\/icons\/([\w-]+)\.svg$/.exec(url);
        if (page) expect(slugs.has(page[1]!), `${p.slug}: broken link ${url}`).toBe(true);
        else if (md) expect(slugs.has(md[1]!), `${p.slug}: broken link ${url}`).toBe(true);
        else if (img) expect(images, `${p.slug}: missing picture ${url}`).toContain(img[1]!);
        else if (icon) expect(ICONS[icon[1]!], `${p.slug}: missing icon ${url}`).toBeDefined();
        else expect(["/docs/", "/docs/llms.txt", "/docs/llms-full.txt", "/docs/tools.json"], `${p.slug}: unknown address ${url}`).toContain(url);
      }
      for (const b of p.buttons) expect(ICONS[b.icon], `${p.slug}: missing icon ${b.icon}`).toBeDefined();
      if (p.icon) expect(ICONS[p.icon], `${p.slug}: missing icon ${p.icon}`).toBeDefined();
    }
  });

  it("every screenshot is used by a page", () => {
    const all = pages.map((p) => p.body).join("\n");
    for (const f of images) expect(all, `unused screenshot ${f}`).toContain(`/docs/img/${f}`);
  });

  it("serves every icon as an SVG file, and the agents' files list every page and tool", () => {
    for (const name of Object.keys(ICONS)) expect(out[`docs/icons/${name}.svg`]).toMatch(/^<svg xmlns/);
    for (const p of pages) expect(out["docs/llms.txt"]).toContain(`/docs/${p.slug}.md`);
    const tools = JSON.parse(out["docs/tools.json"]!).tools as { selector: string; page: string }[];
    expect(tools.length).toBe(pages.flatMap((p) => p.buttons).length);
    expect(tools.find((t) => t.selector === '[data-tool="rect"]')?.page).toBe("/docs/rectangle/");
  });

  it("refuses a page without the front matter it needs", () => {
    expect(() => parsePage("x", "no front matter")).toThrow();
    expect(() => parsePage("x", "---\ntitle: X\ngroup: nowhere\norder: 1\nsummary: s\n---\nbody")).toThrow(/group/);
  });

  it("the screenshot script and its sample files are there to retake the pictures", () => {
    for (const f of ["screenshots.mjs", "sample-picture.png", "sample-plate.dxf"]) expect(existsSync(new URL(`../help/${f}`, import.meta.url)), f).toBe(true);
  });
});
