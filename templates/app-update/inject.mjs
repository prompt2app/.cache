// Runs after the app's own front-end build (beforeBuildCommand, see scripts/app-update.py): puts update.js into the built
// pages. Never fails the build: without it the app is simply packaged without the 新版提醒.
import { existsSync, readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const HOSTS = ["https://prompt2app.cn", "https://prompt2app.dev"];
// <meta http-equiv="Content-Security-Policy">: the check must be allowed to reach the site.
export function allowHosts(csp) {
  const parts = csp.split(";").map((p) => p.trim()).filter(Boolean);
  const find = (name) => parts.findIndex((p) => p.split(/\s+/)[0].toLowerCase() === name);
  let i = find("connect-src");
  if (i < 0) {
    const d = find("default-src");
    if (d < 0) return csp;
    i = parts.push("connect-src " + parts[d].split(/\s+/).slice(1).join(" ")) - 1;
  }
  const src = parts[i].split(/\s+/).slice(1).filter((s) => s !== "'none'");
  parts[i] = ["connect-src", ...src, ...HOSTS.filter((h) => !src.includes(h))].join(" ");
  return parts.join("; ");
}

try {
  const here = dirname(fileURLToPath(import.meta.url));
  const { dist, page } = JSON.parse(readFileSync(join(here, "inject.json"), "utf8"));
  const file = join(dist, page);
  if (!existsSync(file)) throw new Error(`${page} not found in the built front end`);
  let html = readFileSync(file, "utf8");
  if (!html.includes("p2a-update.js")) {
    html = html.replace(/<meta\b[^>]*http-equiv=["']?Content-Security-Policy["']?[^>]*>/i, (tag) =>
      tag.replace(/(content=)(?:"([^"]*)"|'([^']*)')/i, (_, k, a, b) => `${k}"${allowHosts(a ?? b)}"`));
    const tag = '<script defer src="/p2a-update.js"></script>';
    html = /<\/head>/i.test(html) ? html.replace(/<\/head>/i, () => `${tag}</head>`) : `${html}\n${tag}\n`;
    writeFileSync(join(dist, "p2a-update.js"), readFileSync(join(here, "update.js")));
    writeFileSync(file, html);
  }
  console.log(`app update check added to ${page}`);
} catch (err) {
  console.log(`::warning::app update check not added: ${err.message}`);
}
