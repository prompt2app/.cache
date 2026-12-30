// Pictures of an app that is still being written (scripts/live-shots.py runs it, from the folder where Playwright is installed).
//   node live-shots.mjs <built site> <out folder> <tall|wide> <JSON list of further uni-app pages>
// The first screen, then up to three more: the pages given, or what the app's own navigation opens. A screen on which the
// code threw an error is left out. A phone app that turns itself on its side (a landscape game) is taken in a wide window: exit 4
// asks for that.
import http from "node:http";
import fs from "node:fs";
import path from "node:path";
import { chromium } from "playwright";

const [site, out, shape, pages] = [process.argv[2], process.argv[3], process.argv[4], JSON.parse(process.argv[5] || "[]")];
const TYPES = { html: "text/html; charset=utf-8", js: "text/javascript", mjs: "text/javascript", css: "text/css", json: "application/json", svg: "image/svg+xml", png: "image/png", jpg: "image/jpeg", jpeg: "image/jpeg", webp: "image/webp", gif: "image/gif", woff2: "font/woff2", woff: "font/woff", wasm: "application/wasm", mp3: "audio/mpeg" };
const root = path.resolve(site);
const server = http.createServer((q, r) => {
  let f = path.join(root, path.normalize(decodeURIComponent(new URL(q.url, "http://x").pathname)));
  if (f.endsWith(path.sep) || f === root) f = path.join(f, "index.html");
  if (!f.startsWith(root + path.sep) || !fs.existsSync(f) || !fs.statSync(f).isFile()) { r.writeHead(404); r.end(); return; }
  r.writeHead(200, { "content-type": TYPES[path.extname(f).slice(1).toLowerCase()] || "application/octet-stream" });
  fs.createReadStream(f).pipe(r);
});
await new Promise((ok) => server.listen(0, "127.0.0.1", ok));
const home = `http://127.0.0.1:${server.address().port}/`;
const tall = shape === "tall";
const browser = await chromium.launch({ args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--mute-audio"] });
const ctx = await browser.newContext({ viewport: tall ? { width: 390, height: 844 } : { width: 1280, height: 800 }, isMobile: tall, hasTouch: tall, deviceScaleFactor: tall ? 2 : 1, locale: "zh-CN", timezoneId: "Asia/Shanghai" });
const page = await ctx.newPage();
page.setDefaultTimeout(8000);
let broken = false, n = 0;
page.on("pageerror", () => { broken = true; });
page.on("dialog", (d) => d.dismiss().catch(() => {}));
const BAD = /Cannot read propert|is not defined|is not a function|undefined is not|Failed to (?:fetch|resolve|load)|Internal Server Error|404 Not Found/i;
async function keep() {
  await page.waitForTimeout(1800);
  const seen = await page.evaluate(() => ({ text: document.body.innerText.trim(), drawn: !!document.querySelector("canvas, video") || [...document.images].some((i) => i.naturalWidth > 100) }));
  if (!broken && !BAD.test(seen.text) && (seen.text.length > 12 || seen.drawn)) await page.screenshot({ path: path.join(out, `${++n}.png`), timeout: 20000 });
  broken = false;
}
// Presses the first visible thing that says so.
async function press(words, inside = "button, a, [role=button], uni-button, uni-view, [class*=btn]") {
  const all = page.locator(inside).filter({ hasText: words });
  for (let i = 0; i < Math.min(await all.count(), 12); i++) {
    const el = all.nth(i);
    if ((await el.innerText().catch(() => "")).trim().length <= 14 && await el.isVisible().catch(() => false)) { await el.click({ timeout: 2500 }).catch(() => {}); return true; }
  }
  return false;
}
// A game: into it, and a moment later.
async function play() {
  const game = await page.locator("canvas").count() ? /开始|开战|出击|进入游戏|Start|Play|スタート/i : /开始(游戏|战斗|挑战|对战)|进入游戏|出击|Start game|Play now|ゲーム(を)?(開始|スタート)/i;
  if (n < 4 && await press(game)) { await page.waitForTimeout(4000); await keep(); }
}
try {
  await page.goto(home, { waitUntil: "load", timeout: 25000 });
  if (tall) {
    await page.waitForTimeout(1200);
    const turned = await page.evaluate(() => [...document.querySelectorAll("body *")].slice(0, 400).some((e) => {
      const m = /^matrix\(([^)]+)\)/.exec(getComputedStyle(e).transform), r = e.getBoundingClientRect();
      return m && Math.abs(Math.abs(Number(m[1].split(",")[1])) - 1) < 0.01 && r.width > innerWidth * 0.8 && r.height > innerHeight * 0.8;
    }));
    if (turned) { await browser.close(); process.exit(4); }
  }
  await keep();
  if (await page.locator("input[type=password]").count()) { // demo accounts are filled in: one press opens the app
    if (await press(/演示|体验|登\s*录|进入|Demo|Sign in|Log in|ログイン/i)) { await page.waitForTimeout(800); await keep(); }
  }
  if (pages.length) await play();
  for (const p of pages.slice(0, 3)) {
    await page.goto(`${home}#/${p}`, { timeout: 15000 }).catch(() => {});
    await keep();
  }
  if (!pages.length) {
    await play();
    const nav = page.locator("nav a, nav button, aside a, aside button, [role=tab], [role=menuitem], [class*=tabbar] button, [class*=nav] button, [class*=menu] li");
    for (let i = 1; i < Math.min(await nav.count(), 9) && n < 4; i++) {
      const el = nav.nth(i);
      if (/退出|注销|删除|Log ?out|Sign out/i.test(await el.innerText().catch(() => ""))) continue;
      if (!await el.isVisible().catch(() => false)) continue;
      await el.click({ timeout: 2500 }).catch(() => {});
      await keep();
    }
  }
} catch (e) { console.log(String(e.message).split("\n")[0]); }
await browser.close();
server.close();
console.log(`${n} screens`);
process.exit(0);
