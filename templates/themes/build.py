#!/usr/bin/env python3
"""Builds the theme kits: src/base-<group>.css + src/tokens/<id>.css -> <id>.css (web / Tauri) and <id>.uni.css (uni-app,
mini-program safe: :root -> page). Run after changing anything in src/:  python3 templates/themes/build.py"""
import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE / "src"
BAD = [(re.compile(r"(^|[}\s,])\*\s*[{,]"), "the * selector"), (re.compile(r"(^|[}\s,])(html|body)\s*[{,.:]"), "html / body selectors")]

def prefix_rules(css, pre):
    """Put `pre ` in front of every selector (also inside @media blocks)."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    out, i, n = [], 0, len(css)
    while i < n:
        j = css.find("{", i)
        if j < 0:
            break
        head = css[i:j].strip()
        depth, k = 1, j + 1
        while k < n and depth:
            depth += {"{": 1, "}": -1}.get(css[k], 0)
            k += 1
        body = css[j + 1:k - 1]
        if head.startswith("@"):
            out.append(head + "{" + prefix_rules(body, pre) + "}")
        elif head:
            out.append(",".join(pre + " " + sel.strip() for sel in head.split(",")) + "{" + body.strip() + "}")
        i = k
    return "\n".join(out)

def build_all(group, ids):
    """<group>-all.css: every theme of the group in one file, switched by <html data-theme="<id>"> (tTheme in theme-charts.js)."""
    base = (SRC / f"base-{group}.css").read_text(encoding="utf-8")
    parts = [f"/* Prompt2App 界面主题 {group}-all：全部 {group}-* 主题合在一起，用 <html data-theme=\"主题\"> 切换（由 build.py 生成） */\n", base]
    if group == "biz":
        parts.append((SRC / "biz-dropdowns.css").read_text(encoding="utf-8"))
    for tid in ids:
        tokens = (SRC / "tokens" / f"{tid}.css").read_text(encoding="utf-8")
        root, _, extra = tokens.partition("\n}\n")
        sel = f'[data-theme="{tid}"]'
        parts.append(f"\n/* ===== {tid} ===== */\n" + root[root.index(":root"):].replace(":root", sel, 1) + "\n}\n" + prefix_rules(extra, sel) + "\n")
    if group == "biz":
        parts.append((SRC / "biz-layouts.css").read_text(encoding="utf-8"))
    web = "".join(parts)
    for rx, what in BAD:
        if rx.search(web):
            raise SystemExit(f"{group}-all: uses {what}")
    (HERE / f"{group}-all.css").write_text(web, encoding="utf-8")
    print(f"{group}-all.css")

SVG_OPEN = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">'

def build_icons():
    """src/icons.txt -> icons.js (tIcon(name) gives the SVG markup) + icons/<name>.svg (for <image> in mini-programs)."""
    icons = {}
    for line in (SRC / "icons.txt").read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            name, _, inner = line.partition("|")
            icons[name.strip()] = inner.strip()
    out = HERE / "icons"
    out.mkdir(exist_ok=True)
    for name, inner in icons.items():
        (out / f"{name}.svg").write_text(SVG_OPEN + inner + "</svg>\n", encoding="utf-8")
    import json
    js = ("/* Prompt2App 线条图标（由 build.py 从 src/icons.txt 生成）。tIcon(\"home\") 返回 <svg class=\"t-ic\">…</svg>，颜色跟随文字颜色。\n"
          "   名字一览：" + " ".join(icons) + " */\n"
          "(function (root) {\n  var I = " + json.dumps(icons, ensure_ascii=False, separators=(",", ":")) + ";\n"
          "  var OPEN = " + json.dumps(SVG_OPEN.replace("<svg ", '<svg class="t-ic" ')) + ";\n"
          "  root.tIcons = I;\n"
          "  root.tIcon = function (name) { return I[name] ? OPEN + I[name] + \"</svg>\" : \"\"; };\n"
          "  if (typeof module === \"object\" && module.exports) module.exports = { tIcon: root.tIcon, tIcons: I };\n"
          "})(typeof window !== \"undefined\" ? window : this);\n")
    (HERE / "icons.js").write_text(js, encoding="utf-8")
    print(f"icons.js  icons/*.svg ({len(icons)})")

def main():
    for tok in sorted((SRC / "tokens").glob("*.css")):
        tid = tok.stem
        group = tid.split("-")[0]
        base = (SRC / f"base-{group}.css").read_text(encoding="utf-8")
        tokens = tok.read_text(encoding="utf-8")
        head = f"/* Prompt2App 界面主题 {tid}（由 templates/themes/build.py 生成，改 src/ 后重新生成，不要直接改这个文件） */\n"
        # Tokens first (variables), then the shared components, then the theme's own rules again so they win.
        root, _, extra = tokens.partition("\n}\n")
        web = head + root + "\n}\n" + base + "\n/* ===== 主题自己的细节 ===== */\n" + extra
        for rx, what in BAD:
            if rx.search(web):
                raise SystemExit(f"{tid}: uses {what}, which does not work in a mini-program")
        (HERE / f"{tid}.css").write_text(web, encoding="utf-8")
        uni = re.sub(r":root\b", "page", web)
        (HERE / f"{tid}.uni.css").write_text(uni, encoding="utf-8")
        print(f"{tid}.css  {tid}.uni.css")
    build_icons()
    build_all("biz", ["biz-dark", "biz-classic", "biz-modern", "biz-fresh", "biz-glass", "biz-clay", "biz-aurora", "biz-frost"])

main()
