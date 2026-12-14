// Takes the screenshots for the help pages (editor/help/img/). Not part of the build: run it by hand when the Editor's look changes.
//   1. Start the Kerf Server with a demo pupil token (KERF_AUTH_MODE=pins, `kerf-admin create-token --role pupil --id P001`)
//      and the Editor's dev server pointing at it: KERF_SERVER_URL=http://localhost:8000 npx vite --port 5173
//   2. KERF_TOKENS=<token>,<token>,... node help/screenshots.mjs [name ...]   (from editor/; names limit it to those shots)
//      Each signed-in shot uses up one token, so give a fresh pupil per shot (about six): the server brings back a pupil's open
//      tabs, which would put earlier shots' shapes in the picture. Tool shots work without signing in.
// Uses the Playwright that is installed on this computer (require('playwright')).
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";
import { mkdirSync } from "node:fs";

const require = createRequire(import.meta.url);
const { chromium } = require("playwright");
const BASE = process.env.KERF_EDITOR ?? "http://localhost:5173";
const TOKENS = (process.env.KERF_TOKENS ?? "").split(",").filter(Boolean);
const OUT = fileURLToPath(new URL("./img/", import.meta.url));
mkdirSync(OUT, { recursive: true });

const browser = await chromium.launch();

/** A fresh Editor page. bed: [w, h] in mm (a smaller bed makes shapes bigger in the picture). */
async function open({ bed = [200, 140], signedIn = false, w = 1280, h = 800 } = {}) {
  const token = signedIn ? TOKENS.shift() : "";
  if (signedIn && !token) throw new Error("no pupil token left: add more to KERF_TOKENS");
  const ctx = await browser.newContext({ viewport: { width: w, height: h }, deviceScaleFactor: 1 });
  const page = await ctx.newPage();
  page.on("pageerror", (e) => console.log("page error:", e.message));
  await page.addInitScript(([bedJson, token]) => {
    if (bedJson) localStorage.setItem("kerf.bed", bedJson);
    if (token) sessionStorage.setItem("kerf.email.editor", JSON.stringify({ token, baseUrl: "" }));
  }, [bed ? JSON.stringify({ widthMm: bed[0], heightMm: bed[1] }) : "", token]);
  await page.goto(`${BASE}/editor/${signedIn ? "" : "?offline=1"}`);
  await page.waitForSelector("#canvas");
  await page.waitForTimeout(1200);
  // The canvas can be sized before the page has settled (it then looks squashed until the window is resized): resize once.
  await page.evaluate(() => window.dispatchEvent(new Event("resize"))); await page.waitForTimeout(200);
  // Find where bed millimetres are on the page: draw a rectangle between two known screen points (snap off), read its X, Y, W, H, undo it.
  const r = await page.locator("#canvas").boundingBox();
  const p1 = { x: r.x + r.width * 0.3, y: r.y + r.height * 0.7 }, p2 = { x: r.x + r.width * 0.6, y: r.y + r.height * 0.4 };
  await page.uncheck("#snap");
  await page.click('[data-tool="rect"]');
  await page.mouse.move(p1.x, p1.y); await page.mouse.down(); await page.mouse.move(p2.x, p2.y, { steps: 5 }); await page.mouse.up();
  const num = async (id) => Number(await page.inputValue(id));
  const [X, Y, W, H] = [await num("#px"), await num("#py"), await num("#pw"), await num("#ph")];
  await page.keyboard.press("Control+z"); await page.check("#snap"); await page.click('[data-tool="select"]'); await page.waitForTimeout(100);
  const sx = (p2.x - p1.x) / W, sy = (p1.y - p2.y) / H;
  const at = (x, y) => ({ x: p1.x + (x - X) * sx, y: p1.y - (y - Y) * sy });
  const E = {
    page, ctx, at,
    async tool(sel) { await page.click(sel); await page.waitForTimeout(100); },
    async click(x, y, opts) { const p = at(x, y); await page.mouse.click(p.x, p.y, opts); await page.waitForTimeout(80); },
    async dbl(x, y) { const p = at(x, y); await page.mouse.dblclick(p.x, p.y); await page.waitForTimeout(80); },
    async move(x, y) { const p = at(x, y); await page.mouse.move(p.x, p.y, { steps: 4 }); await page.waitForTimeout(80); },
    async drag(x1, y1, x2, y2, { up = true } = {}) {
      const a = at(x1, y1), b = at(x2, y2);
      await page.mouse.move(a.x, a.y); await page.mouse.down();
      await page.mouse.move(b.x, b.y, { steps: 8 });
      if (up) await page.mouse.up();
      await page.waitForTimeout(100);
    },
    async key(k) { await page.keyboard.press(k); await page.waitForTimeout(100); },
    async rect(x1, y1, x2, y2) { await E.tool('[data-tool="rect"]'); await E.drag(x1, y1, x2, y2); },
    async circle(cx, cy, r) { await E.tool('[data-tool="circle"]'); await E.drag(cx, cy, cx + r, cy); },
    async line(x1, y1, x2, y2) { await E.tool('[data-tool="line"]'); await E.drag(x1, y1, x2, y2); },
    async pen(pts, finish = "Enter") { await E.tool('[data-tool="pen"]'); for (const [x, y] of pts) await E.click(x, y); if (finish) await E.key(finish); },
    async selectAll() { await E.tool('[data-tool="select"]'); await E.drag(-8, -8, 208, 148); },
    async selectBox(x1, y1, x2, y2) { await E.tool('[data-tool="select"]'); await E.drag(x1, y1, x2, y2); },
    async shot(name, clip = "stage") {
      await page.waitForTimeout(250);
      let box;
      if (clip === "full") box = undefined;
      else if (clip === "dialog") box = await page.locator("dialog[open]").last().boundingBox();
      else if (typeof clip === "string") {
        const stage = await page.locator("#stage").boundingBox();
        if (clip === "stage") box = stage;
        else { const side = await page.locator("#side").boundingBox(); box = { x: stage.x, y: stage.y, width: side.x + side.width - stage.x, height: stage.height }; }
      } else box = clip;
      await page.screenshot({ path: `${OUT}${name}.png`, clip: box });
      console.log("shot", name);
    },
    async close() { await ctx.close(); },
  };
  return E;
}

const SEL = '[data-tool="select"]';
const SHOTS = {
  // ---- basic flow (the default bed, the whole window) ----
  "flow-editor": async () => { const E = await open({ bed: null, h: 860, signedIn: true }); await E.shot("flow-editor", "full"); return E; },
  "flow-sign-in": async () => { const E = await open({ bed: null, h: 860 }); await E.page.goto(`${BASE}/sign-in`); await E.page.waitForTimeout(1200); await E.shot("flow-sign-in", "full"); return E; },
  "flow-topbar": async () => { const E = await open({ bed: null, h: 860, signedIn: true }); await E.shot("flow-topbar", { x: 0, y: 0, width: 1280, height: 110 }); return E; },
  "flow-draw": async () => { const E = await open();
    await E.rect(20, 20, 120, 90); await E.circle(45, 55, 12); await E.circle(95, 55, 12);
    await E.tool("#layer-score"); await E.tool('[data-tool="text"]'); await E.click(50, 100);
    await E.page.fill("#t-content", "My box"); await E.page.locator("#t-content").blur();
    await E.tool(SEL); await E.click(180, 130);
    await E.shot("flow-draw", "stage+side"); return E; },
  "flow-layers": async () => { const E = await open(); await E.rect(20, 20, 120, 90);
    await E.shot("flow-layers", await E.page.locator("#layerbar").boundingBox()); return E; },
  "flow-checks": async () => { const E = await open(); await E.rect(20, 20, 80, 80); await E.pen([[110, 20], [180, 20], [180, 80], [120, 90]]);
    await E.tool("#act-openpaths"); await E.shot("flow-checks", "stage"); return E; },
  "flow-send": async () => { const E = await open({ signedIn: true }); await E.rect(20, 20, 120, 90); await E.circle(70, 55, 15);
    await E.page.waitForTimeout(1800); await E.page.click("#cutting-btn"); await E.page.click("#srv-send"); await E.page.waitForSelector("dialog[open]");
    await E.shot("flow-send", "dialog"); return E; },
  "flow-sent": async () => { const E = await open({ signedIn: true }); await E.rect(20, 20, 120, 90);
    await E.page.waitForTimeout(1800); await E.page.click("#cutting-btn"); await E.page.click("#srv-send"); await E.page.waitForSelector("dialog[open]");
    await E.page.locator("dialog[open] button", { hasText: /^Send$/ }).click(); await E.page.waitForTimeout(2500);
    await E.shot("flow-sent", "dialog"); return E; },
  "flow-myfiles": async () => { const E = await open({ signedIn: true }); await E.rect(20, 20, 120, 90); await E.page.waitForTimeout(2500); await E.page.click("#srv-status"); await E.page.click("#srv-files"); await E.page.waitForSelector("dialog[open]");
    await E.page.waitForTimeout(800); await E.shot("flow-myfiles", "dialog"); return E; },
  // ---- draw tools ----
  select: async () => { const E = await open(); await E.rect(20, 30, 70, 80); await E.circle(130, 60, 25); await E.tool(SEL);
    await E.drag(10, 20, 90, 95, { up: false }); await E.shot("tool-select", "stage"); await E.page.mouse.up(); return E; },
  pen: async () => { const E = await open(); await E.tool('[data-tool="pen"]'); for (const [x, y] of [[30, 30], [120, 30], [140, 90], [70, 110]]) await E.click(x, y);
    await E.move(40, 40); await E.shot("tool-pen", "stage"); return E; },
  spline: async () => { const E = await open(); await E.tool('[data-tool="spline"]'); for (const [x, y] of [[20, 40], [60, 100], [100, 50], [140, 100]]) await E.click(x, y);
    await E.move(175, 50); await E.shot("tool-spline", "stage"); return E; },
  rect: async () => { const E = await open(); await E.rect(30, 30, 140, 100); await E.shot("tool-rect", "stage+side"); return E; },
  rrect: async () => { const E = await open(); await E.tool('[data-tool="rrect"]'); await E.page.fill("#rrad", "12"); await E.drag(30, 30, 140, 100); await E.shot("tool-rrect", "stage+side"); return E; },
  ellipse: async () => { const E = await open(); await E.tool('[data-tool="ellipse"]'); await E.drag(30, 30, 160, 100); await E.shot("tool-ellipse", "stage"); return E; },
  star: async () => { const E = await open(); await E.tool('[data-tool="star"]'); await E.drag(100, 70, 100, 125); await E.shot("tool-star", "stage+side"); return E; },
  circle: async () => { const E = await open(); await E.tool('[data-tool="circle"]'); await E.drag(100, 70, 150, 70); await E.shot("tool-circle", "stage"); return E; },
  polygon: async () => { const E = await open(); await E.tool('[data-tool="polygon"]'); await E.page.fill("#sides", "6"); await E.drag(100, 70, 150, 70); await E.shot("tool-polygon", "stage+side"); return E; },
  line: async () => { const E = await open(); await E.tool('[data-tool="line"]'); await E.drag(30, 30, 160, 110); await E.shot("tool-line", "stage"); return E; },
  text: async () => { const E = await open(); await E.tool('[data-tool="text"]'); await E.click(40, 60); await E.page.fill("#t-content", "Kerf"); await E.page.fill("#t-size", "30");
    await E.page.locator("#t-size").press("Enter"); await E.shot("tool-text", "stage+side"); return E; },
  // ---- edit ----
  nodes: async () => { const E = await open(); await E.tool('[data-tool="spline"]'); for (const [x, y] of [[20, 40], [60, 100], [100, 50], [140, 100]]) await E.click(x, y); await E.key("Enter");
    await E.tool('[data-tool="nodes"]'); await E.click(60, 100); await E.shot("tool-nodes", "stage"); return E; },
  join: async () => { const E = await open(); await E.line(30, 30, 100, 30); await E.line(100, 30, 100, 100); await E.line(100, 100, 30, 30);
    await E.tool("#act-openpaths"); await E.selectAll(); await E.shot("tool-join-before", "stage"); await E.tool("#act-join"); await E.shot("tool-join", "stage"); return E; },
  close: async () => { const E = await open(); await E.pen([[40, 30], [140, 30], [140, 100], [40, 100]]); await E.tool("#act-openpaths"); await E.shot("tool-close-before", "stage");
    await E.selectAll(); await E.tool("#act-close"); await E.tool(SEL); await E.click(190, 130); await E.shot("tool-close", "stage"); return E; },
  openpaths: async () => { const E = await open(); await E.rect(20, 30, 80, 100); await E.pen([[100, 30], [180, 30], [180, 100], [110, 110]]);
    await E.tool("#layer-score"); await E.line(30, 15, 170, 15); await E.tool(SEL); await E.click(190, 135); await E.tool("#act-openpaths"); await E.shot("tool-openpaths", "stage"); return E; },
  dupes: async () => { const E = await open(); await E.rect(30, 30, 100, 100); await E.rect(30, 30, 100, 100); await E.line(100, 30, 170, 30); await E.line(130, 30, 170, 30);
    await E.tool(SEL); await E.click(190, 135); await E.tool("#act-dupes"); await E.page.waitForTimeout(300); await E.shot("tool-dupes", "stage+side"); return E; },
  explode: async () => { const E = await open(); await E.rect(40, 30, 140, 100); await E.tool("#act-explode"); await E.tool(SEL); await E.click(190, 135); await E.click(140, 60); await E.shot("tool-explode", "stage"); return E; },
  tab: async () => { const E = await open(); await E.rect(40, 30, 160, 110); await E.tool('[data-tool="tab"]'); await E.click(100, 110); await E.click(40, 70); await E.tool(SEL); await E.click(190, 135); await E.shot("tool-tab", "stage"); return E; },
  "tabs-auto": async () => { const E = await open(); await E.rect(40, 30, 160, 110); await E.tool("#act-tabs"); await E.shot("tool-tabs-auto", "stage+side"); return E; },
  offset: async () => { const E = await open(); await E.tool('[data-tool="star"]'); await E.drag(100, 70, 100, 115); await E.tool('[data-tool="offset"]'); await E.page.fill("#off-dist", "6"); await E.page.locator("#off-dist").blur(); await E.shot("tool-offset", "stage+side"); return E; },
  trim: async () => { const E = await open(); await E.rect(30, 30, 110, 100); await E.circle(110, 65, 35); await E.tool('[data-tool="trim"]'); await E.move(145, 65); await E.shot("tool-trim", "stage"); return E; },
  radius: async () => { const E = await open(); await E.rect(40, 30, 160, 110); await E.tool('[data-tool="radius"]'); await E.page.fill("#radius", "15"); await E.page.locator("#radius").blur(); await E.click(160, 110); await E.click(40, 110); await E.shot("tool-radius", "stage+side"); return E; },
  "round-all": async () => { const E = await open(); await E.rect(40, 30, 160, 110); await E.tool('[data-tool="radius"]'); await E.page.fill("#radius", "10"); await E.page.locator("#radius").blur(); await E.tool(SEL); await E.click(160, 70); await E.tool("#round-all"); await E.shot("tool-round-all", "stage"); return E; },
  measure: async () => { const E = await open(); await E.rect(40, 30, 160, 110); await E.tool('[data-tool="measure"]'); await E.drag(40, 30, 160, 110, { up: false }); await E.shot("tool-measure", "stage"); await E.page.mouse.up(); return E; },
  dim: async () => { const E = await open(); await E.rect(40, 30, 160, 100); await E.tool('[data-tool="dim"]'); await E.click(40, 100); await E.click(160, 100); await E.click(100, 118); await E.tool(SEL); await E.click(190, 135); await E.shot("tool-dim", "stage"); return E; },
  dimr: async () => { const E = await open(); await E.circle(100, 70, 40); await E.tool('[data-tool="dimr"]'); await E.click(140, 70); await E.click(150, 110); await E.tool(SEL); await E.click(190, 135); await E.shot("tool-dimr", "stage"); return E; },
  "dim-auto": async () => { const E = await open(); await E.tool('[data-tool="star"]'); await E.drag(100, 65, 100, 115); await E.tool("#act-dim-auto"); await E.tool(SEL); await E.click(190, 135); await E.shot("tool-dim-auto", "stage"); return E; },
  gimbal: async () => { const E = await open(); await E.rect(60, 40, 140, 100); await E.tool(SEL); await E.click(190, 135); await E.click(60, 70); await E.key("g"); await E.shot("tool-gimbal", "stage"); return E; },
  // ---- combine and arrange ----
  boolean: async () => { const E = await open(); await E.rect(40, 30, 120, 100); await E.circle(120, 60, 30); await E.selectAll(); await E.shot("tool-boolean-before", "stage");
    for (const [id, name] of [["#b-union", "union"], ["#b-intersect", "intersect"], ["#b-subtract", "subtract"]]) {
      await E.tool(id); await E.tool(SEL); await E.click(190, 135); await E.shot(`tool-${name}`, "stage"); await E.key("Control+z"); await E.selectAll(); }
    return E; },
  group: async () => { const E = await open(); await E.rect(40, 40, 90, 90); await E.circle(130, 65, 25); await E.selectAll(); await E.tool("#group"); await E.tool(SEL); await E.click(190, 135); await E.click(65, 40); await E.shot("tool-group", "stage+side"); return E; },
  ungroup: async () => { const E = await open(); await E.rect(40, 40, 90, 90); await E.circle(130, 65, 25); await E.selectAll(); await E.tool("#group"); await E.tool("#ungroup"); await E.tool(SEL); await E.click(190, 135); await E.click(65, 40); await E.shot("tool-ungroup", "stage"); return E; },
  flip: async () => { const E = await open(); await E.tool('[data-tool="text"]'); await E.click(20, 50); await E.page.fill("#t-content", "Kerf"); await E.page.fill("#t-size", "30"); await E.page.locator("#t-size").press("Enter");
    await E.tool(SEL); await E.click(190, 135); await E.selectBox(10, 40, 110, 95); await E.shot("tool-flip-before", "stage"); await E.tool("#flip-h"); await E.shot("tool-flip", "stage"); return E; },
  linear: async () => { const E = await open(); await E.circle(20, 20, 8); await E.tool("#act-linear"); await E.page.waitForSelector("dialog[open]"); await E.shot("tool-linear", "stage+side"); return E; },
  circular: async () => { const E = await open(); await E.rect(95, 100, 105, 120); await E.tool("#act-circular"); await E.page.waitForSelector("dialog[open]"); await E.shot("tool-circular", "stage+side"); return E; },
  align: async () => { const E = await open(); await E.rect(40, 20, 70, 40); await E.circle(110, 80, 18); await E.rect(30, 95, 90, 125); await E.selectAll(); await E.shot("tool-align-before", "stage");
    await E.tool('[data-align="left"]'); await E.shot("tool-align", "stage"); return E; },
  space: async () => { const E = await open(); await E.rect(20, 50, 40, 90); await E.circle(70, 70, 12); await E.rect(150, 55, 180, 85); await E.selectAll(); await E.shot("tool-space-before", "stage");
    await E.tool("#dist-h"); await E.shot("tool-space", "stage"); return E; },
  // ---- special tools ----
  "box-net": async () => { const E = await open({ bed: [240, 200], h: 860 }); await E.page.click("#tools-btn"); await E.page.click('[data-menu="box-net"]'); await E.page.waitForSelector("dialog[open]"); await E.shot("special-box-net-dialog", "dialog");
    await E.page.locator("dialog[open] button", { hasText: "Add net" }).click(); await E.tool(SEL); await E.page.mouse.click(1000, 700); await E.shot("special-box-net", "stage"); return E; },
  "finger-box": async () => { const E = await open({ bed: null, h: 860 }); await E.page.click("#tools-btn"); await E.page.click('[data-menu="finger-box"]'); await E.page.waitForSelector("dialog[open]"); await E.shot("special-finger-box-dialog", "dialog");
    await E.page.locator("dialog[open] button", { hasText: "Add panels" }).click(); await E.tool(SEL); await E.page.mouse.click(1000, 700); await E.shot("special-finger-box", "stage"); return E; },
  "test-grid": async () => { const E = await open({ h: 860 }); await E.page.click("#tools-btn"); await E.page.click('[data-menu="test-grid"]'); await E.page.waitForSelector("dialog[open]"); await E.shot("special-test-grid-dialog", "dialog");
    await E.page.locator("dialog[open] button", { hasText: "Add grid" }).click(); await E.tool(SEL); await E.page.mouse.click(1000, 700); await E.shot("special-test-grid", "stage"); return E; },
  "kerf-test": async () => { const E = await open({ h: 860 }); await E.page.click("#tools-btn"); await E.page.click('[data-menu="kerf-test"]'); await E.page.waitForSelector("dialog[open]"); await E.shot("special-kerf-test-dialog", "dialog");
    await E.page.locator("dialog[open] button", { hasText: "Add coupon" }).click(); await E.tool(SEL); await E.page.mouse.click(1000, 700); await E.shot("special-kerf-test", "stage"); return E; },
  trace: async () => { const E = await open({ h: 860 }); await E.page.click("#files-btn"); const fc = E.page.waitForEvent("filechooser"); await E.page.click("#imp-img");
    await (await fc).setFiles(fileURLToPath(new URL("./sample-picture.png", import.meta.url))); await E.page.waitForSelector("dialog[open]"); await E.page.waitForTimeout(1500); await E.shot("special-trace", "full"); return E; },
  "import-dxf": async () => { const E = await open({ h: 860 }); await E.page.click("#files-btn"); const fc = E.page.waitForEvent("filechooser"); await E.page.click("#imp");
    await (await fc).setFiles(fileURLToPath(new URL("./sample-plate.dxf", import.meta.url))); await E.page.waitForTimeout(1500); await E.shot("special-import-dxf", "full"); return E; },
  tabs: async () => { const E = await open({ h: 860 }); await E.rect(20, 20, 80, 70); await E.page.click("#tab-new"); await E.circle(100, 70, 30); await E.shot("special-file-tabs", { x: 0, y: 0, width: 900, height: 120 }); return E; },
};

const only = process.argv.slice(2);
for (const [name, run] of Object.entries(SHOTS)) {
  if (only.length && !only.includes(name)) continue;
  try { const E = await run(); await E.close(); } catch (e) { console.log("FAILED", name, e.message.split("\n")[0]); }
}
await browser.close();
