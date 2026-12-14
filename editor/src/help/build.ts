// The public help pages at /docs/ (for pupils and for AI agents). The pages are written in Markdown in editor/help/pages/;
// this turns them into the files served under /docs/: one HTML page per Markdown page, the Markdown itself, every tool icon
// as an SVG file, an index for agents (llms.txt, llms-full.txt) and a machine-readable list of the tools (tools.json).
// Used by the `kerf-help` plugin in vite.config.ts (build and `npm run dev`) and tested in tests/help.test.ts. Runs in Node only.
import { marked } from "marked";
import { ICONS } from "../icons";

export type Group = "start" | "flow" | "tools" | "special";

/** One palette button documented on a page: its icon name (src/icons.ts), its label and the CSS selector of the button in the Editor. */
export interface Button { icon: string; label: string; selector: string }

export interface Page {
  slug: string; // "rectangle"; "index" is the front page
  title: string;
  group: Group;
  order: number;
  summary: string;
  section?: string; // tools: Draw, Edit, Check, Measure, Arrange, Repeat, Align
  icon?: string; // the big icon at the top of the page
  where?: string; // where to find it in the Editor, in words
  shortcut?: string;
  buttons: Button[];
  body: string; // Markdown, without the front matter
}

export const GROUPS: { id: Group; title: string }[] = [
  { id: "start", title: "Start here" },
  { id: "flow", title: "1. From blank page to laser" },
  { id: "tools", title: "2. The tools" },
  { id: "special", title: "3. Special tools" },
];

export const TOOL_SECTIONS = ["Draw", "Edit", "Check", "Measure", "Combine", "Arrange", "Repeat", "Align"];

const esc = (s: string) => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");

/** Read a page: `---` front matter of `key: value` lines (and `buttons:` followed by `- icon | label | selector` lines), then Markdown. */
export function parsePage(slug: string, text: string): Page {
  const m = /^---\n([\s\S]*?)\n---\n?([\s\S]*)$/.exec(text.replace(/\r\n/g, "\n"));
  if (!m) throw new Error(`${slug}: no front matter`);
  const meta: Record<string, string> = {};
  const buttons: Button[] = [];
  let inButtons = false;
  for (const line of m[1]!.split("\n")) {
    if (!line.trim()) continue;
    const item = /^\s*-\s+(.*)$/.exec(line);
    if (item && inButtons) {
      const [icon, label, selector] = item[1]!.split("|").map((x) => x.trim());
      if (!icon || !label || !selector) throw new Error(`${slug}: a button needs "icon | label | selector": ${line}`);
      buttons.push({ icon, label, selector });
      continue;
    }
    const kv = /^([a-z]+):\s*(.*)$/.exec(line);
    if (!kv) throw new Error(`${slug}: cannot read front matter line: ${line}`);
    inButtons = kv[1] === "buttons";
    if (!inButtons) meta[kv[1]!] = kv[2]!.trim();
  }
  for (const k of ["title", "group", "order", "summary"]) if (!meta[k]) throw new Error(`${slug}: front matter needs ${k}`);
  if (!GROUPS.some((g) => g.id === meta.group)) throw new Error(`${slug}: unknown group ${meta.group}`);
  return {
    slug, title: meta.title!, group: meta.group as Group, order: Number(meta.order), summary: meta.summary!,
    section: meta.section, icon: meta.icon, where: meta.where, shortcut: meta.shortcut, buttons, body: m[2]!.trim() + "\n",
  };
}

/** Pages in reading order: by group, then section (tools), then order. */
export function sortPages(pages: Page[]): Page[] {
  const g = (p: Page) => GROUPS.findIndex((x) => x.id === p.group);
  const s = (p: Page) => (p.section ? TOOL_SECTIONS.indexOf(p.section) : -1);
  return [...pages].sort((a, b) => g(a) - g(b) || s(a) - s(b) || a.order - b.order || a.title.localeCompare(b.title));
}

export const pageUrl = (p: Page) => (p.slug === "index" ? "/docs/" : `/docs/${p.slug}/`);
export const mdUrl = (p: Page) => `/docs/${p.slug}.md`;

/** A tool icon as a standalone SVG file (dark strokes on transparent, like the Editor's palette). */
export function iconFile(name: string): string {
  const body = ICONS[name];
  if (!body) throw new Error(`no icon called ${name}`);
  return `<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="#1f2937" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" color="#1f2937">${body}</svg>\n`;
}

/** The Markdown served for a page (for agents and anyone who wants the plain text): front matter as facts, then the page. */
export function markdownFile(p: Page): string {
  const facts = [
    `title: ${p.title}`, `summary: ${p.summary}`, `url: ${pageUrl(p)}`,
    ...(p.section ? [`section: ${p.section}`] : []), ...(p.where ? [`where: ${p.where}`] : []), ...(p.shortcut ? [`shortcut: ${p.shortcut}`] : []),
    ...(p.buttons.length ? ["buttons:", ...p.buttons.map((b) => `  - icon: /docs/icons/${b.icon}.svg\n    label: ${b.label}\n    selector: '${b.selector}'`)] : []),
  ];
  return `---\n${facts.join("\n")}\n---\n\n# ${p.title}\n\n${p.body}`;
}

function nav(pages: Page[], current: Page): string {
  const parts: string[] = [];
  for (const g of GROUPS) {
    const inGroup = pages.filter((p) => p.group === g.id);
    if (!inGroup.length) continue;
    const items: string[] = [];
    let section = "";
    for (const p of inGroup) {
      if (p.section && p.section !== section) { section = p.section; items.push(`<li class="sec">${esc(section)}</li>`); }
      const ico = p.icon ? `<img class="ico" src="/docs/icons/${p.icon}.svg" alt="">` : "";
      items.push(`<li><a href="${pageUrl(p)}"${p === current ? ' aria-current="page"' : ""}>${ico}${esc(p.title)}</a></li>`);
    }
    parts.push(`<h2>${esc(g.title)}</h2><ul>${items.join("")}</ul>`);
  }
  return parts.join("");
}

/** The whole HTML page. */
export function htmlFile(p: Page, pages: Page[]): string {
  const i = pages.indexOf(p);
  const prev = pages[i - 1], next = pages[i + 1];
  const head = [
    p.icon ? `<img class="hero-ico" src="/docs/icons/${p.icon}.svg" alt="${esc(p.title)} icon">` : "",
    `<div><h1>${esc(p.title)}</h1><p class="summary">${esc(p.summary)}</p></div>`,
  ].join("");
  const facts = [
    p.where ? `<dt>Where</dt><dd>${esc(p.where)}</dd>` : "",
    p.shortcut ? `<dt>Shortcut</dt><dd>${esc(p.shortcut)}</dd>` : "",
    p.buttons.length > 1 ? `<dt>Buttons</dt><dd>${p.buttons.map((b) => `<span class="btn"><img class="ico" src="/docs/icons/${b.icon}.svg" alt="">${esc(b.label)}</span>`).join(" ")}</dd>` : "",
  ].join("");
  const body = marked.parse(p.body, { async: false });
  return `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>${esc(p.title)} · Kerf help</title>
<meta name="description" content="${esc(p.summary)}">
<link rel="icon" href="/icon.svg" type="image/svg+xml">
<link rel="alternate" type="text/markdown" href="${mdUrl(p)}" title="This page as Markdown">
<link rel="stylesheet" href="/docs/help.css">
</head>
<body>
<header class="top"><a class="brand" href="/docs/"><img src="/icon.svg" alt="">Kerf help</a><span class="spacer"></span><a href="/editor/">Open the Editor</a></header>
<div class="wrap">
<nav class="side" aria-label="Help pages">${nav(pages, p)}</nav>
<main>
<div class="hero">${head}</div>
${facts ? `<dl class="facts">${facts}</dl>` : ""}
<article>
${body}
</article>
<nav class="pager" aria-label="Next and previous">${prev ? `<a href="${pageUrl(prev)}">&larr; ${esc(prev.title)}</a>` : "<span></span>"}${next ? `<a href="${pageUrl(next)}">${esc(next.title)} &rarr;</a>` : ""}</nav>
<footer><a href="${mdUrl(p)}">This page as Markdown</a> · <a href="/docs/llms.txt">For AI agents: llms.txt</a> · <a href="/docs/tools.json">tools.json</a></footer>
</main>
</div>
</body>
</html>
`;
}

/** llms.txt (https://llmstxt.org): what Kerf is and a link to every page's Markdown, by group. */
export function llmsTxt(pages: Page[]): string {
  const lines = [
    "# Kerf help",
    "",
    "> Kerf is a web app for designing parts to cut on a school's laser cutter. Pupils draw in the Kerf Editor (/editor/), then send the design to the Kerf Server, where a teacher approves it and it is cut at a laser station. Units are millimetres. These pages explain the Editor for pupils and for AI agents.",
    "",
    "Facts an agent needs: there are three layers (Cut = all the way through, Score = a line on the surface, Ignore = drawn but never cut). The bed is Y-up with the origin at the bottom-left. Sign-in is only through the school account (one Sign in button); Kerf has no passwords of its own. Every tool's button has a stable CSS selector, listed in /docs/tools.json. The full text of every page is in /docs/llms-full.txt.",
    "",
  ];
  for (const g of GROUPS) {
    const inGroup = pages.filter((p) => p.group === g.id);
    if (!inGroup.length) continue;
    lines.push(`## ${g.title}`, "");
    for (const p of inGroup) lines.push(`- [${p.title}](${mdUrl(p)}): ${p.summary}`);
    lines.push("");
  }
  return lines.join("\n");
}

export const llmsFullTxt = (pages: Page[]): string => pages.map(markdownFile).join("\n\n");

/** Every documented palette button, for agents driving the Editor: label, icon, selector and the page that explains it. */
export function toolsJson(pages: Page[]): string {
  const tools = pages.flatMap((p) => p.buttons.map((b) => ({
    label: b.label, selector: b.selector, icon: `/docs/icons/${b.icon}.svg`, section: p.section ?? null, page: pageUrl(p), markdown: mdUrl(p), summary: p.summary,
  })));
  return JSON.stringify({ about: "The tool buttons of the Kerf Editor (/editor/). Click a button with its CSS selector; the page explains how the tool works.", tools }, null, 2) + "\n";
}

/** Everything under /docs/ except the screenshots (copied as they are): output path (inside dist/) -> contents. */
export function buildHelp(sources: Record<string, string>, css: string): Record<string, string> {
  const pages = sortPages(Object.entries(sources).map(([slug, text]) => parsePage(slug, text)));
  const out: Record<string, string> = {};
  for (const p of pages) {
    out[p.slug === "index" ? "docs/index.html" : `docs/${p.slug}/index.html`] = htmlFile(p, pages);
    out[`docs/${p.slug}.md`] = markdownFile(p);
  }
  for (const name of Object.keys(ICONS)) out[`docs/icons/${name}.svg`] = iconFile(name);
  out["docs/llms.txt"] = llmsTxt(pages);
  out["docs/llms-full.txt"] = llmsFullTxt(pages);
  out["docs/tools.json"] = toolsJson(pages);
  out["docs/help.css"] = css;
  return out;
}
