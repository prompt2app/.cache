#!/usr/bin/env python3
"""Pictures of a built website and the faults a program can see, for the AI to look at (scripts/site-look.sh runs it).

  look.py <dist folder with index.html> <out folder> [--pages <pages.json>] ["#/pages/menu/menu" more hash routes ...]

Writes <page>-pc-1.png, -2 … (1280x800 screens, two in a picture) and <page>-phone-1.png … (390x844 screens, four side by
side) and prints the file names and a list of problems. Needs Chrome only: the page is shown in frames of its real size
that are scrolled one screen further each, so 100vh and pictures that load on scroll are as a visitor sees them."""
import functools, http.server, json, os, pathlib, re, shutil, subprocess, sys, tempfile, threading

HARNESS = r"""<!doctype html><meta charset="utf-8"><style>body{margin:0;background:#777}#b{display:flex;flex-wrap:wrap;gap:0 GAPpx;width:SHEETpx}
iframe{border:0;display:block;width:Wpx;height:Hpx;background:#fff}</style><div id="b"></div><pre id="r" hidden></pre><script>
var W=+"W_",H=+"H_",MAX=+"MAX_",src=SRC,box=document.getElementById("b"),out=document.getElementById("r");
function frame(y,done){var f=document.createElement("iframe");f.src=src;box.appendChild(f);f.onload=function(){setTimeout(function(){
  try{var w=f.contentWindow;w.scrollTo(0,y);setTimeout(function(){w.scrollTo(0,y);done&&done(f)},1200)}catch(e){done&&done(f)}},2500)}}
function look(f){var d=f.contentDocument,w=f.contentWindow,p=[],seen={};
  function add(t){if(!seen[t]&&p.length<40){seen[t]=1;p.push(t)}}
  function name(e){return e.tagName.toLowerCase()+(e.className&&e.className.split?"."+e.className.trim().split(/\s+/).join("."):"")+" 「"+(e.innerText||e.placeholder||e.getAttribute("aria-label")||"").trim().replace(/\s+/g," ").slice(0,24)+"」"}
  function shown(e){var r=e.getBoundingClientRect(),c=w.getComputedStyle(e);return r.width>1&&r.height>1&&c.visibility!="hidden"&&+c.opacity>.01}
  var sw=d.documentElement.scrollWidth;if(sw>W+1){add("the page scrolls sideways: "+sw+"px wide in a "+W+"px window");
    d.querySelectorAll("body *").forEach(function(e){var r=e.getBoundingClientRect();if(shown(e)&&r.right>W+1&&r.left<W&&!(e.parentElement&&e.parentElement.getBoundingClientRect().right>W+1))add("reaches past the right edge: "+name(e))})}
  d.querySelectorAll("button,input:not([type=checkbox]):not([type=radio]):not([type=range]):not([type=hidden]):not([type=file]),select,textarea").forEach(function(e){if(!shown(e))return;
    var c=w.getComputedStyle(e);if(e.closest("uni-input,uni-textarea"))return;
    if(/outset|inset/.test(c.borderTopStyle)||(e.tagName=="BUTTON"&&c.backgroundColor=="rgb(239, 239, 239)"))add("still has the browser's default look (no style reached it): "+name(e))});
  d.querySelectorAll("img").forEach(function(i){if(i.complete&&!i.naturalWidth&&i.getAttribute("src"))add("picture does not load: "+i.getAttribute("src").slice(0,120))});
  // Goods, cases, articles …: three or more alike with a picture each, and nothing to click in them (numbered or timed steps may stay still).
  function opens(e){for(var x=e,i=0;x&&i<3;x=x.parentElement,i++)if(/^(A|BUTTON|UNI-BUTTON|UNI-NAVIGATOR)$/.test(x.tagName)||x.getAttribute("role")=="button"||w.getComputedStyle(x).cursor=="pointer")return true;
    return [].some.call(e.querySelectorAll("*"),function(x){return /^(A|BUTTON|UNI-BUTTON|UNI-NAVIGATOR)$/.test(x.tagName)||w.getComputedStyle(x).cursor=="pointer"})}
  var groups={};d.querySelectorAll("img,uni-image").forEach(function(i){var r=i.getBoundingClientRect();if(r.width<90||r.height<70)return;
    for(var e=i.parentElement,k=0;e&&k<5&&e!=d.body;e=e.parentElement,k++){var same=[].filter.call(e.parentElement?e.parentElement.children:[],function(s){return s.tagName==e.tagName&&s.className==e.className&&s.querySelector("img,uni-image")&&(s.innerText||"").trim()});
      if(same.length>=3){if(!opens(e)&&!same.every(function(s){return /^\s*(\d{1,2}([:.：、\s]|\D|\d\D)|第)/.test(s.innerText)}))groups[e.tagName+"."+e.className]=[e,same.length];break}}});
  Object.keys(groups).forEach(function(g){add(groups[g][1]+" cards with a picture, and a click on them does nothing (open a detail view; clickable things have cursor:pointer): "+name(groups[g][0]))});
  // List bullets on picture cards: the page lost its styles.
  var dots=[].filter.call(d.querySelectorAll("li"),function(e){var c=w.getComputedStyle(e);return c.display=="list-item"&&c.listStyleType=="disc"&&e.querySelector("img,uni-image")});
  if(dots.length>1)add(dots.length+" cards show the browser's list bullets and have no layout: the styles of this page are missing (were they left in another page's <style scoped>?): "+name(dots[0]));
  var text=(d.body.innerText||"").trim();if(text.length<40)add("the page is almost empty");
  return{h:Math.max(d.documentElement.scrollHeight,d.body.scrollHeight),problems:p,photos:[].filter.call(d.querySelectorAll("img,uni-image>div"),function(e){var r=e.getBoundingClientRect();return r.width>=120&&r.height>=90}).length}}
frame(0,function(f){var r;try{r=look(f)}catch(e){r={h:H,problems:["could not look into the page: "+e],photos:0}}
  var n=Math.min(MAX,Math.max(1,Math.ceil(r.h/H)));r.n=n;for(var i=1;i<n;i++)frame(Math.min(i*H,Math.max(0,r.h-H)));out.textContent=JSON.stringify(r)});
</script>"""


def find_chrome():
    for c in (os.environ.get("CHROME"), "google-chrome", "google-chrome-stable", "chromium", "chromium-browser",
              "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"):
        if c and shutil.which(c):
            return c
    return None


class Server(http.server.ThreadingHTTPServer):
    request_queue_size = 256
    daemon_threads = True


class Handler(http.server.SimpleHTTPRequestHandler):
    pages = {}

    def log_message(self, *a):
        pass

    def do_GET(self):
        body = self.pages.get(self.path.split("?")[0])
        if body is None:
            return super().do_GET()
        self.send_response(200)
        self.send_header("content-type", "text/html; charset=utf-8")
        self.send_header("content-length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def routes_of(pages_json):
    text = re.sub(r"^\s*//.*$|/\*.*?\*/", "", pathlib.Path(pages_json).read_text(encoding="utf-8"), flags=re.M | re.S)
    text = re.sub(r",(\s*[}\]])", r"\1", text)
    names = [p["path"] for p in json.loads(text).get("pages", []) if p.get("path")]
    return ["#/"] + ["#/" + n for n in names[1:4]]


def main():
    args = sys.argv[1:]
    routes = []
    if "--pages" in args:
        i = args.index("--pages")
        try:
            routes = routes_of(args[i + 1])
        except (OSError, ValueError, KeyError, IndexError) as e:
            print(f"pages.json not read ({e}): only the first page", file=sys.stderr)
        del args[i:i + 2]
    if len(args) < 2:
        raise SystemExit(__doc__)
    dist, out = pathlib.Path(args[0]), pathlib.Path(args[1])
    routes = args[2:] or routes or ["#/"]
    if not (dist / "index.html").is_file():
        raise SystemExit(f"no index.html in {dist}")
    chrome = find_chrome()
    if not chrome:
        print("NO CHROME")
        return 3
    from PIL import Image

    out.mkdir(parents=True, exist_ok=True)
    srv = Server(("127.0.0.1", 0), functools.partial(Handler, directory=str(dist)))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    problems, files = [], []
    with tempfile.TemporaryDirectory() as tmp:
        def shoot(i, route, kind, w, h, most, per):
            gap = 0 if kind == "pc" else 12
            sheet_w, sheet_h = (w, h * most) if kind == "pc" else ((w + gap) * per, h * -(-most // per))
            page = HARNESS.replace("GAP", str(gap)).replace("SHEET", str(sheet_w)).replace("W_", str(w)).replace("H_", str(h)) \
                .replace("MAX_", str(most)).replace("SRC", json.dumps("/index.html" + route)) \
                .replace("width:Wpx", f"width:{w}px").replace("height:Hpx", f"height:{h}px")
            path = f"/__look-{i}-{kind}.html"
            Handler.pages[path] = page.encode()
            raw = pathlib.Path(tmp, f"{i}-{kind}.png")
            base = [chrome, "--headless=new", "--no-sandbox", "--disable-gpu", "--hide-scrollbars", "--mute-audio",
                    f"--user-data-dir={tmp}/{i}-{kind}", f"--window-size={max(sheet_w, 500)},{sheet_h}",
                    "--virtual-time-budget=16000"]
            url = f"http://127.0.0.1:{srv.server_port}{path}"
            try:
                r = subprocess.run(base + [f"--screenshot={raw}", "--dump-dom", url], capture_output=True, text=True, timeout=90)
                m = re.search(r'<pre id="r"[^>]*>(.*?)</pre>', r.stdout, re.S)
                if not m or not m.group(1):  # some versions do one of the two per run
                    r = subprocess.run(base + ["--dump-dom", url], capture_output=True, text=True, timeout=90)
                    m = re.search(r'<pre id="r"[^>]*>(.*?)</pre>', r.stdout, re.S)
            except subprocess.TimeoutExpired:
                problems.append(f"{route} ({kind}): the page did not finish loading in 90 s")
                return
            import html
            info = json.loads(html.unescape(m.group(1))) if m and m.group(1) else {"n": 1, "problems": [], "photos": 0, "h": 0}
            problems.extend(f"{route} ({kind}): {p}" for p in info["problems"])
            if not raw.is_file():
                return
            name = re.sub(r"[^A-Za-z0-9]+", "-", route.split("?")[0]).strip("-") or "home"
            im = Image.open(raw).convert("RGB")
            n = info.get("n", 1)
            if kind == "pc":
                parts = [im.crop((0, k * h, w, min(n, k + per) * h)) for k in range(0, n, per)]
            else:
                parts = [im.crop((0, k // per * h, min(per, n - k) * (w + gap), (k // per + 1) * h)) for k in range(0, n, per)]
            for k, part in enumerate(parts, 1):
                f = out / f"{name}-{kind}-{k}.png"
                part.save(f)
                files.append(str(f))
            if i == 0 and kind == "pc" and info["photos"] < 3:
                problems.append(f"{route}: only {info['photos']} photos on the home page (a website lives on real photos; fine only for site-tech, which shows the product's screens)")

        for i, route in enumerate(routes[:5]):
            shoot(i, route, "pc", 1280, 800, 8, 2)
            shoot(i, route, "phone", 390, 844, 8, 4)
    srv.shutdown()
    print("PICTURES")
    print("\n".join(sorted(files)))
    print(f"PROBLEMS {len(problems)}")
    print("\n".join("- " + p for p in problems))
    return 0


if __name__ == "__main__":
    sys.exit(main())
