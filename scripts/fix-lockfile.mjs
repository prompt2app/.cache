#!/usr/bin/env node
// Repairs pnpm-lock.yaml entries that have a registry tarball but no "integrity" (2026-12-23: every dev session and
// screenshot run of one app failed with ERR_PNPM_MISSING_TARBALL_INTEGRITY). The official registry's integrity is
// added, so no version moves. An entry that cannot be repaired drops the lockfile: pnpm resolves again.
// Usage: node fix-lockfile.mjs [app dir]   (before `pnpm install`; changes nothing when the lockfile is complete)
import fs from "node:fs";
import path from "node:path";

const file = path.join(process.argv[2] || ".", "pnpm-lock.yaml");
if (!fs.existsSync(file)) process.exit(0);

let text = fs.readFileSync(file, "utf8");
const bare = /resolution: \{tarball: (https:\/\/registry\.(?:npmjs\.org|npmmirror\.com)\/([^\s}]+)\/-\/[^\s}]+\.tgz)\}/g;
const found = [...text.matchAll(bare)];
if (!found.length) process.exit(0);

try {
  for (const [line, url, name] of found) {
    const short = name.split("/").pop();
    const version = url.slice(url.lastIndexOf("/") + 1, -".tgz".length).slice(short.length + 1);
    const res = await fetch(`https://registry.npmjs.org/${name}/${version}`, { signal: AbortSignal.timeout(20000) });
    const integrity = res.ok ? (await res.json()).dist?.integrity : "";
    if (!/^sha512-[A-Za-z0-9+/=]+$/.test(integrity || "")) throw new Error(`no integrity for ${name}@${version}`);
    text = text.replace(line, () => `resolution: {integrity: ${integrity}, tarball: ${url}}`);
    console.log(`lockfile: added integrity of ${name}@${version}`);
  }
  fs.writeFileSync(file, text);
} catch (e) {
  console.log(`::warning::lockfile: ${e.message}; removing pnpm-lock.yaml so pnpm resolves again`);
  fs.rmSync(file);
}
