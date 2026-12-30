#!/usr/bin/env python3
"""Reads the web pages a user gave (their product site, an online PDF) for a PPT / 文档 job: the text of each page and
real screenshots, so the deck can describe the product with its real content and show its real screens.

Usage:  python3 scripts/web-capture.py <out dir> <url> [<url> ...] [--max-pages 10] [--images]
        python3 scripts/web-capture.py --urls <this request.txt> <REQUEST.md> <generate|revise>   (prints the addresses)

  <out dir>/index.md            what was read: each page's title, address, text file and screenshots
  <out dir>/pages/NN.md         the visible text of page NN (headings kept as Markdown headings)
  <out dir>/shots/NN-a.png ...  screenshots of page NN, 1440x900 each: the top of the page, then further down
  <out dir>/pdf/NN.txt, NN-p1.png ...  an online PDF: its text, and its first pages as pictures

  <out dir>/images/NN-MM.jpg    with --images (scripts/read-web.sh, for apps): the pictures inside page NN's content, in
                                full; the text marks where each one stands: ［图 MM：images/NN-MM.jpg］
  <out dir>/result.json         {"asked", "read", "failed": [addresses the user gave that could not be read], "images",
                                "pages": [{"url", "title", "chars", "images", "shots"}]}

Starting from each address it also opens the same site's main pages (product, features, cases, pricing, docs ...)
found in its menus, up to --max-pages pages in all. Only public http(s) addresses; never local or private ones.
Fails soft: a page that does not load is skipped; the script always ends with exit code 0 when it wrote index.md.
"""
import hashlib
import io
import ipaddress
import json
import os
import re
import socket
import subprocess
import sys
import time
import urllib.request
from urllib.parse import urljoin, urlparse, urldefrag

W, H = 1440, 900
FAKE_IP = ipaddress.ip_network("198.18.0.0/15")
SHOTS_PER_PAGE = 3
TEXT_LIMIT = 30000
# Links worth following first: what a product introduction needs.
GOOD = re.compile(r"产品|功能|特性|特色|介绍|方案|解决|案例|客户|场景|价格|定价|授权|版本|对比|演示|示例|模板|清单|设计器|关于|"
                  r"product|feature|solution|case|customer|pricing|price|plan|demo|doc|about|showcase|example|gallery|tour",
                  re.I)
# Followed last: rarely what an introduction needs (long logs, videos, downloads, support desks).
LOW = re.compile(r"日志|更新|log|changelog|release|视频|video|教程|下载|download|会员|vip|支持|help|support|faq|常见问题|"
                 r"备案|beian|privacy|隐私|terms|条款|github\.com|gitee\.com|bilibili", re.I)
# An article: its links lead to other articles, not to more of the same product.
ARTICLE_HOSTS = {"mp.weixin.qq.com"}
# A page that opened but only says "prove you are human" / "deleted": nothing of what the user meant was read.
BLOCKED = re.compile(r"环境异常|完成验证后即可继续访问|该内容已被发布者删除|此内容因违规无法查看|链接已过期|"
                     r"verify you are human|checking your browser|just a moment|enable javascript and cookies", re.I)
IMAGES_PER_PAGE, IMAGES_ALL, IMAGE_SIDE = 30, 40, 1800
BAD = re.compile(r"login|signin|sign-in|register|signup|logout|cart|account|javascript:|mailto:|tel:|登录|注册|"
                 r"\.(zip|exe|dmg|apk|msi|tar|gz|rar|7z|mp4|mp3|jpg|jpeg|png|gif|svg|webp)(\?|$)", re.I)


def public(url):
    """http(s) on a public address only (the runner must not be pointed at metadata or local services)."""
    try:
        u = urlparse(url)
        if u.scheme not in ("http", "https") or not u.hostname:
            return False
        for info in socket.getaddrinfo(u.hostname, u.port or (443 if u.scheme == "https" else 80)):
            ip = ipaddress.ip_address(info[4][0])
            if ip in FAKE_IP:
                continue  # a proxy's fake-ip answer (198.18.0.0/15) stands for a real outside address
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified:
                return False
        return True
    except Exception:
        return False


def norm(url):
    """One key for one page: no scheme, no www., no trailing slash."""
    u = urlparse(urldefrag(url)[0])
    return (u.hostname or "").removeprefix("www.") + (u.path.rstrip("/") or "") + ("?" + u.query if u.query else "")


def is_pdf(url):
    if urlparse(url).path.lower().endswith(".pdf"):
        return True
    try:
        req = urllib.request.Request(url, method="HEAD", headers={"user-agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=15) as r:
            return "pdf" in (r.headers.get("content-type") or "").lower()
    except Exception:
        return False


def grab_pdf(url, out, n, lines):
    os.makedirs(f"{out}/pdf", exist_ok=True)
    path = f"{out}/pdf/{n:02d}.pdf"
    try:
        req = urllib.request.Request(url, headers={"user-agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=60) as r, open(path, "wb") as f:
            left = 60 * 1024 * 1024
            while left > 0:
                chunk = r.read(min(1 << 20, left))
                if not chunk:
                    break
                f.write(chunk)
                left -= len(chunk)
        subprocess.run(["pdftotext", "-layout", path, f"{out}/pdf/{n:02d}.txt"], timeout=120, check=False)
        subprocess.run(["pdftoppm", "-png", "-r", "80", "-l", "12", path, f"{out}/pdf/{n:02d}-p"], timeout=180, check=False)
        os.remove(path)
        pics = sorted(p for p in os.listdir(f"{out}/pdf") if p.startswith(f"{n:02d}-p"))
        lines.append(f"## {n:02d}. PDF：{url}\n\n- 文字：`pdf/{n:02d}.txt`\n- 前 {len(pics)} 页的图片：" +
                     "、".join(f"`pdf/{p}`" for p in pics) + "\n")
        return True
    except Exception as e:
        print(f"web-capture: PDF {url} failed: {e}", file=sys.stderr)
        lines.append(f"## {n:02d}. PDF：{url}\n\n（没能下载或读取这个 PDF。）\n")
        return False


TEXT_JS = r"""() => {
  const skip = new Set(["SCRIPT","STYLE","NOSCRIPT","SVG","IFRAME","CANVAS","VIDEO","TEMPLATE"]);
  const out = [];
  const pics = (el) => { for (const i of el.querySelectorAll("img[data-p2a-pic]")) out.push(`[[p2a-pic-${i.dataset.p2aPic}]]`); };
  const walk = (el) => {
    if (el.tagName === "IMG" && el.dataset.p2aPic) { out.push(`[[p2a-pic-${el.dataset.p2aPic}]]`); return; }
    if (skip.has(el.tagName)) return;
    const st = getComputedStyle(el);
    if (st.display === "none" || st.visibility === "hidden") return;
    const t = el.tagName;
    if (/^H[1-4]$/.test(t)) { const s = el.innerText.trim(); if (s) out.push("\n" + "#".repeat(+t[1]) + " " + s.replace(/\s+/g, " ")); pics(el); return; }
    if (t === "P" || t === "LI" || t === "TD" || t === "TH" || t === "FIGCAPTION" || t === "BLOCKQUOTE") {
      const s = el.innerText.trim().replace(/\s+/g, " "); if (s) out.push((t === "LI" ? "- " : "") + s); pics(el); return;
    }
    let own = "";
    for (const n of el.childNodes) if (n.nodeType === 3) own += n.textContent;
    own = own.trim().replace(/\s+/g, " ");
    if (own && own.length > 1) out.push(own);
    for (const c of el.children) walk(c);
  };
  walk(document.body);
  const seen = new Set();
  return out.filter((l) => { const k = l.trim(); if (!k || seen.has(k)) return false; seen.add(k); return true; }).join("\n");
}"""

# The pictures of the page's content (the article when there is one), numbered in reading order. Lazy pictures keep
# their real address in data-src; ones already known to be small (icons, avatars) are left out.
PICS_JS = r"""(max) => {
  const root = document.querySelector("#js_content") || document.querySelector("article") || document.querySelector("main") || document.body;
  const out = [], seen = new Set();
  for (const i of root.querySelectorAll("img")) {
    if (out.length >= max) break;
    const lazy = i.dataset.src || i.dataset.original || i.dataset.lazySrc || "";
    if (i.naturalWidth > 1 && !lazy && (i.naturalWidth < 240 || i.naturalHeight < 120)) continue;
    let u = "";
    try { u = new URL(lazy || i.currentSrc || i.src, location.href).href; } catch { continue; }
    if (!/^https?:/.test(u) || seen.has(u)) continue;
    seen.add(u); i.dataset.p2aPic = String(out.length); out.push(u);
  }
  return out;
}"""

HIDE_FLOATS_JS = r"""(keepTop) => {
  for (const el of document.querySelectorAll("body *")) {
    const st = getComputedStyle(el);
    if (st.position !== "fixed" && st.position !== "sticky") continue;
    const r = el.getBoundingClientRect();
    if (keepTop && r.top <= 4 && r.height < 160 && r.width > innerWidth * 0.6) continue;
    el.style.setProperty("visibility", "hidden", "important");
  }
}"""

LINKS_JS = r"""() => [...document.querySelectorAll("a[href]")].map((a) => ({
  href: a.href, text: (a.innerText || a.title || "").trim().replace(/\s+/g, " ").slice(0, 40),
  nav: !!a.closest("header,nav,[class*=nav],[class*=menu],[class*=header]")
}))"""


def fetch_picture(ctx, url, referer):
    """The bytes of one picture; every redirect is checked too, so it never leads to a private address."""
    for _ in range(4):
        if not public(url):
            return None
        r = ctx.request.get(url, headers={"referer": referer}, timeout=15000, max_redirects=0)
        if r.status in (301, 302, 303, 307, 308) and r.headers.get("location"):
            url = urljoin(url, r.headers["location"])
            continue
        body = r.body() if r.ok else b""
        return body if 0 < len(body) <= 20 * 1024 * 1024 else None
    return None


def save_pictures(ctx, page, urls, out, n, room, seen, until):
    """{index in urls: file} of the pictures kept: real content, not icons, each one once."""
    from PIL import Image
    os.makedirs(f"{out}/images", exist_ok=True)
    kept = {}
    for i, u in enumerate(urls):
        if len(kept) >= room or time.time() > until:
            break
        try:
            data = fetch_picture(ctx, u, page.url)
            if not data or hashlib.sha256(data).digest() in seen:
                continue
            seen.add(hashlib.sha256(data).digest())
            im = Image.open(io.BytesIO(data))
            if im.width < 240 or im.height < 120:
                continue
            im = im.convert("RGBA")
            flat = Image.new("RGB", im.size, "white")
            flat.paste(im, mask=im.getchannel("A"))
            flat.thumbnail((IMAGE_SIDE, IMAGE_SIDE * 3))
            name = f"images/{n:02d}-{len(kept) + 1:02d}.jpg"
            flat.save(f"{out}/{name}", quality=88)
            kept[i] = name
        except Exception as e:  # an SVG, a broken file, a slow server: the other pictures still count
            print(f"web-capture: a picture was skipped ({type(e).__name__})", file=sys.stderr)
    return kept


def mark_pictures(text, kept):
    """The markers TEXT_JS left -> where the picture's file is; markers of pictures not kept go away."""
    def put(m):
        name = kept.get(int(m.group(1)))
        return f"［图 {int(name[-6:-4])}：{name}］" if name else ""
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"\[\[p2a-pic-(\d+)\]\]", put, text))


URL_RE = re.compile(r"https?://[^\s<>\"'()（）\[\]【】「」，。、；！？]+")


def request_urls(now_file, request_file, mode):
    """The addresses to read: those in this request; a change request that talks about the site or screenshots
    without giving one uses the earlier request's. Our own sites are never read."""
    now = open(now_file, encoding="utf-8", errors="replace").read()
    found = URL_RE.findall(now)
    if not found and mode == "revise" and re.search(r"官网|网站|网页|截图|链接|网址|页面|screenshot|website", now, re.I):
        found = URL_RE.findall(open(request_file, encoding="utf-8", errors="replace").read())
    seen = []
    for u in found:
        u = u.rstrip(".,;:!?")
        if u not in seen and not re.search(r"prompt2app\.dev|p2app\.cn|github\.com/prompt2app", u):
            seen.append(u)
    return seen[:5]


def main():
    args = sys.argv[1:]
    if args[:1] == ["--urls"]:  # python3 web-capture.py --urls <this request> <REQUEST.md> <mode>
        print("\n".join(request_urls(args[1], args[2], args[3] if len(args) > 3 else "")))
        return 0
    max_pages = 10
    if "--max-pages" in args:
        i = args.index("--max-pages")
        max_pages = max(1, min(20, int(args[i + 1])))
        del args[i:i + 2]
    images = "--images" in args
    args = [a for a in args if a != "--images"]
    if len(args) < 2:
        print(__doc__, file=sys.stderr)
        return 2
    out, starts, failed, pictures, pages = args[0], [], [], 0, []
    for u in args[1:]:
        u = urldefrag(u.strip().rstrip("。，,.;；)）】」'\""))[0]
        if u and u not in starts and public(u):
            starts.append(u)
        elif u and u not in starts:
            failed.append(u)
    os.makedirs(f"{out}/pages", exist_ok=True)
    os.makedirs(f"{out}/shots", exist_ok=True)
    lines = ["# 用户给的网址：读到的内容和截图\n",
             "这些是用户给的网址上真实的内容（文字 + 截图" + ("+ 正文里的图片原图" if images else "") + "）。" +
             ("要做的应用以这里为准，图片要逐张看（见 CLAUDE.md）。\n" if images else
              "PPT 的内容以这里为准，截图可以裁剪后放进 PPT（见 CLAUDE.md）。\n")]
    n = 0
    web = []
    for u in starts:
        if is_pdf(u):
            n += 1
            if not grab_pdf(u, out, n, lines):
                failed.append(u)
            else:
                try:
                    chars = os.path.getsize(f"{out}/pdf/{n:02d}.txt") // 3
                except OSError:
                    chars = 0
                pages.append({"url": u, "title": os.path.basename(urlparse(u).path), "chars": chars, "shots": [],
                              "images": sorted(f"pdf/{p}" for p in os.listdir(f"{out}/pdf") if p.startswith(f"{n:02d}-p"))})
        else:
            web.append(u)
    if web:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            lines.append("（没能打开网页：机器上没有浏览器。）\n")
            failed += web
            web = []
    if web:
        with sync_playwright() as p:
            # The Google Chrome already on the GitHub machine; Playwright's own Chromium when there is none.
            try:
                browser = p.chromium.launch(channel="chrome")
            except Exception:
                browser = p.chromium.launch()
            ctx = browser.new_context(viewport={"width": W, "height": H}, locale="zh-CN", device_scale_factor=1,
                                      user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                                                 "(KHTML, like Gecko) Chrome/131.0 Safari/537.36")
            page = ctx.new_page()
            queue = [(u, "", 0) for u in web]  # (address, link text, priority: lower first)
            done, read, seen, again = set(), set(), set(), set()
            asked = {norm(u): u for u in web}
            hosts = {urlparse(u).hostname.removeprefix("www.") for u in web}
            t0 = time.time()
            first = n  # the PDFs read above do not count against the pages
            limit = 200 if images else 360  # an app's user is waiting; a deck needs more pages
            while queue and n - first < max_pages and time.time() - t0 < limit:
                queue.sort(key=lambda q: q[2])
                url, label, _ = queue.pop(0)
                key = norm(url)
                if key in done:
                    continue
                done.add(key)
                if not public(url):
                    continue
                try:
                    page.goto(url, wait_until="domcontentloaded", timeout=30000)
                    try:
                        page.wait_for_load_state("networkidle", timeout=8000)
                    except Exception:
                        pass
                    # Scroll down once so lazy pictures and sections load, then back to the top.
                    page.evaluate("async () => { for (let y = 0; y < Math.min(document.body.scrollHeight, 9000); y += 700) { scrollTo(0, y); await new Promise(r => setTimeout(r, 120)); } scrollTo(0, 0); }")
                    page.wait_for_timeout(800)
                    if norm(page.url) != key:  # redirected to a page already read
                        if norm(page.url) in done:
                            read.add(key)
                            continue
                        done.add(norm(page.url))
                    title = (page.title() or label or url).strip()[:80]
                    found = page.evaluate(PICS_JS, IMAGES_PER_PAGE) if images else []
                    text = page.evaluate(TEXT_JS)[:TEXT_LIMIT]
                    if len(text) < 600 and BLOCKED.search(title + text):
                        raise RuntimeError("blocked page")
                    if len(re.sub(r"\[\[p2a-pic-\d+\]\]", "", text).strip()) < 40 and not found:
                        continue
                    n += 1
                    read.add(key)
                    kept = save_pictures(ctx, page, found, out, n, IMAGES_ALL - pictures, seen, t0 + limit) if found else {}
                    pictures += len(kept)
                    text = mark_pictures(text, kept)
                    with open(f"{out}/pages/{n:02d}.md", "w", encoding="utf-8") as f:
                        f.write(f"# {title}\n\n来源：{page.url}\n\n{text}\n")
                    height = page.evaluate("document.body.scrollHeight")
                    shots = []
                    for k in range(SHOTS_PER_PAGE):
                        y = k * H
                        if k and y + H // 3 > height:
                            break
                        page.evaluate(f"scrollTo(0, {y})")
                        page.wait_for_timeout(400)
                        # Floating things (promo bars, chat buttons, cookie notices) cover the page: hide them; the
                        # site's own menu bar stays on the first shot only.
                        page.evaluate(HIDE_FLOATS_JS, k == 0)
                        name = f"shots/{n:02d}-{'abc'[k]}.png"
                        page.screenshot(path=f"{out}/{name}")
                        shots.append(name)
                    lines.append(f"## {n:02d}. {title}\n\n- 地址：{page.url}\n- 文字：`pages/{n:02d}.md`（{len(text)} 字）\n- 截图（{W}x{H}，从页面顶部往下）：" +
                                 "、".join(f"`{s}`" for s in shots) + "\n" +
                                 (f"- 正文图片原图 {len(kept)} 张：" + "、".join(f"`{x}`" for x in kept.values()) + "\n" if kept else ""))
                    pages.append({"url": page.url, "title": title, "chars": len(text), "images": list(kept.values()), "shots": shots})
                    if urlparse(page.url).hostname in ARTICLE_HOSTS:
                        continue
                    # Same-site pages from this one's menus, the useful ones first.
                    # Menu links in their order first; product pages up, logs / videos / downloads down.
                    for i, a in enumerate(page.evaluate(LINKS_JS)):
                        h = urldefrag(a["href"])[0]
                        hu = urlparse(h)
                        if hu.scheme not in ("http", "https") or (hu.hostname or "").removeprefix("www.") not in hosts:
                            continue
                        if BAD.search(h) or BAD.search(a["text"]) or norm(h) in done:
                            continue
                        both = a["text"] + " " + hu.path
                        pri = (0 if a["nav"] else 10) + i / 1000 - (5 if GOOD.search(both) else 0) + (30 if LOW.search(both) else 0)
                        queue.append((h, a["text"], pri))
                except Exception as e:
                    # No address here: this log is public.
                    print(f"web-capture: a page failed ({type(e).__name__})", file=sys.stderr)
                    if key in asked and key not in again and key not in read:  # the user's own address: once more
                        again.add(key)
                        done.discard(key)
                        queue.append((url, label, 0))
            browser.close()
            failed += [u for k, u in asked.items() if k not in read]
    if n == 0:
        lines.append("（一个网页也没有打开：地址打不开、需要登录，或者不是公开地址。按用户写的内容来做，并在完成总结里说明。）\n")
    elif failed:
        lines.append("## 没有读到的网址\n\n" + "\n".join(f"- {u}" for u in failed) + "\n")
    with open(f"{out}/result.json", "w", encoding="utf-8") as f:
        json.dump({"asked": len(starts) + sum(u not in starts for u in failed), "read": n, "failed": failed, "images": pictures, "pages": pages}, f, ensure_ascii=False)
    with open(f"{out}/index.md", "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    print(f"web-capture: {n} pages/files, {pictures} pictures, {len(failed)} addresses not read")
    return 0


if __name__ == "__main__":
    sys.exit(main())
