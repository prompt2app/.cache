// 新版提醒 (put in by the factory when the app is packaged, scripts/app-update.py; not part of the app's source).
// Asks prompt2app whether the author has listed a newer version and shows a small card. Sends only the app's id and platform.
(() => {
  const C = __P2A_CONFIG__;
  const T = window.__TAURI_INTERNALS__;
  if (!T || window.top !== window || window.__p2aUpdate) return;
  window.__p2aUpdate = true;
  const label = T.metadata && T.metadata.currentWindow && T.metadata.currentWindow.label;
  if (label && label !== C.label) return;

  const KEY = "p2a-update", HOUR = 3600e3;
  const load = () => { try { return JSON.parse(localStorage.getItem(KEY)) || {}; } catch { return {}; } };
  const save = (v) => { try { localStorage.setItem(KEY, JSON.stringify({ ...load(), ...v })); } catch {} };
  const lang = (document.documentElement.lang || navigator.language || "zh").slice(0, 2).toLowerCase();
  const W = {
    zh: { title: (v) => `有新版本 ${v}`, get: "去下载", skip: "跳过这版", later: "稍后", copied: "下载地址已复制，请在浏览器里打开", open: "请在浏览器里打开：" },
    ja: { title: (v) => `新しいバージョン ${v} があります`, get: "ダウンロード", skip: "このバージョンをスキップ", later: "後で", copied: "ダウンロード先をコピーしました。ブラウザーで開いてください", open: "ブラウザーで開いてください：" },
    en: { title: (v) => `Version ${v} is available`, get: "Download", skip: "Skip this version", later: "Later", copied: "Download link copied. Open it in your browser", open: "Open in your browser: " },
  }[lang === "zh" || lang === "ja" ? lang : "en"];

  async function ask() {
    const cn = /^Asia\/(Shanghai|Chongqing|Urumqi|Harbin)$/.test(Intl.DateTimeFormat().resolvedOptions().timeZone || "");
    for (const host of cn ? ["prompt2app.cn", "prompt2app.dev"] : ["prompt2app.dev", "prompt2app.cn"]) {
      const stop = new AbortController();
      const timer = setTimeout(() => stop.abort(), 10000);
      try {
        const res = await fetch(`https://${host}/api/app-update/${C.job}?platform=${C.platform}`, { signal: stop.signal, credentials: "omit", cache: "no-store" });
        if (res.ok) return (await res.json()).update;
      } catch {} finally { clearTimeout(timer); }
    }
    return null;
  }

  // Every style is set from script: the app's CSP may forbid <style>, and the app's own CSS must not reach the card.
  const el = (tag, style, text) => {
    const e = document.createElement(tag);
    Object.assign(e.style, style);
    if (text) e.textContent = text;
    return e;
  };

  function show(u) {
    const dark = matchMedia("(prefers-color-scheme: dark)").matches;
    const ink = dark ? "#f2f3f5" : "#1c1e22", soft = dark ? "#a9adb6" : "#5f6570", line = dark ? "#3c3f47" : "#dfe2e7";
    const narrow = innerWidth < 480;
    const host = el("div", { all: "initial", position: "fixed", zIndex: "2147483647", right: narrow ? "12px" : "20px", left: narrow ? "12px" : "auto",
      bottom: narrow ? "calc(env(safe-area-inset-bottom, 0px) + 16px)" : "20px" });
    host.id = "p2a-update";
    const card = el("div", { boxSizing: "border-box", width: narrow ? "100%" : "320px", padding: "16px", borderRadius: "12px", background: dark ? "#26282e" : "#fff",
      color: ink, border: `1px solid ${line}`, boxShadow: "0 8px 28px rgba(0,0,0,.18)", font: "14px/1.5 system-ui, -apple-system, 'Segoe UI', 'PingFang SC', 'Microsoft YaHei', sans-serif", textAlign: "left" });
    card.setAttribute("role", "dialog");
    card.setAttribute("aria-label", W.title(u.version));
    card.append(el("div", { fontSize: "15px", fontWeight: "600" }, W.title(u.version)));
    if (u.notes) card.append(el("div", { marginTop: "6px", color: soft, fontSize: "13px", whiteSpace: "pre-line", overflowWrap: "anywhere", maxHeight: "120px", overflowY: "auto" }, u.notes));
    const row = el("div", { display: "flex", flexWrap: "wrap", gap: "8px", marginTop: "14px", alignItems: "center" });
    const button = (text, main, run) => {
      const b = el("button", { font: "inherit", fontSize: "13px", lineHeight: "20px", padding: "6px 12px", borderRadius: "8px", cursor: "pointer", whiteSpace: "nowrap",
        border: `1px solid ${main ? "#2563eb" : line}`, background: main ? "#2563eb" : "transparent", color: main ? "#fff" : ink }, text);
      b.type = "button";
      b.addEventListener("click", run);
      row.append(b);
    };
    const close = () => host.remove();
    const later = () => { save({ until: Date.now() + 24 * HOUR }); close(); };
    button(W.get, true, async () => {
      if (await openPage(u.url)) return later();
      // The address first: the clipboard may never answer.
      const note = el("div", { marginTop: "10px", fontSize: "13px", color: soft, overflowWrap: "anywhere", whiteSpace: "pre-line", userSelect: "text", webkitUserSelect: "text" }, `${W.open}\n${u.url}`);
      if (card.lastChild !== row) card.lastChild.remove();
      card.append(note);
      try { await navigator.clipboard.writeText(u.url); note.textContent = `${W.copied}\n${u.url}`; } catch {}
    });
    button(W.skip, false, () => { save({ skip: u.version }); close(); });
    button(W.later, false, later);
    card.append(row);
    // The app's own shortcuts and click handlers stay out of it.
    for (const t of ["click", "pointerdown", "pointerup", "mousedown", "mouseup", "touchstart", "touchend", "keydown", "keyup", "contextmenu"]) host.addEventListener(t, (e) => e.stopPropagation());
    host.attachShadow({ mode: "open" }).append(card);
    document.documentElement.append(host);
  }

  async function openPage(url) {
    for (const [cmd, args] of [["plugin:opener|open_url", { url }], ["plugin:shell|open", { path: url }]]) {
      try { await T.invoke(cmd, args); return true; } catch {}
    }
    return false;
  }

  let busy = false;
  async function check() {
    if (busy || document.getElementById("p2a-update")) return;
    // A pet, a mini bar: too small for the card. Looked at again at the next check.
    if (innerWidth < 280 || innerHeight < 240 || (load().until || 0) > Date.now()) return;
    busy = true;
    try {
      const u = await ask();
      if (u && typeof u.version === "string" && /^https:\/\/prompt2app\.(cn|dev)\/shared\//.test(u.url) && load().skip !== u.version) {
        show({ version: u.version.slice(0, 20), url: u.url, notes: typeof u.notes === "string" ? u.notes.slice(0, 400) : "" });
      }
    } finally { busy = false; }
  }
  setTimeout(check, 15000);
  setInterval(check, 12 * HOUR);
})();
