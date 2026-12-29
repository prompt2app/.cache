#!/usr/bin/env python3
"""Calls a running JeecgBoot with the module loaded (scripts/verify-jeecg.sh step 4).

Usage:  jeecg-smoke.py <project dir> <base url, e.g. http://127.0.0.1:8080/jeecg-boot>
  - logs in as admin / 123456 (/sys/mLogin: the API login without a captcha)
  - the module's top-level menus (sys_permission rows with parent_id NULL in the project's SQL) are in admin's menu
    (/sys/permission/getUserPermissionByToken)
  - GET <controller path>/list?pageNo=1&pageSize=10 for every controller of the module answers success
Prints one line per problem; exit 1 when there is any.
"""
import datetime
import importlib.util
import json
import os
import re
import sys
import urllib.parse
import urllib.request

here = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("jeecg_check", os.path.join(here, "jeecg-check.py"))
jc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(jc)


def call(url, token=None, body=None):
    req = urllib.request.Request(url, data=json.dumps(body).encode() if body is not None else None,
                                 method="POST" if body is not None else "GET",
                                 headers={"content-type": "application/json", **({"X-Access-Token": token} if token else {})})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return r.status, json.loads(r.read().decode("utf-8", "replace") or "{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode("utf-8", "replace") or "{}")
        except ValueError:
            return e.code, {}
    except Exception as e:  # noqa: BLE001
        return 0, {"message": str(e)}


def main(root, base):
    errs = []
    st, d = call(base + "/sys/mLogin", body={"username": "admin", "password": "123456"})
    token = (d.get("result") or {}).get("token") if isinstance(d, dict) else None
    if not token:
        print(f"admin login failed (HTTP {st}): {str(d)[:300]}")
        return 1

    files = list(jc.walk(os.path.abspath(root)))
    sql = "\n".join(jc.strip_sql_comments(jc.read(p)) for p in files if p.endswith(".sql"))
    tops = [r for r in jc.inserts(sql, "sys_permission") if not r.get("parent_id")]
    st, d = call(base + "/sys/permission/getUserPermissionByToken", token)
    menu = json.dumps((d.get("result") or {}).get("menu") or [], ensure_ascii=False) if isinstance(d, dict) else ""
    for r in tops:
        if (r.get("name") or "") not in menu:
            errs.append(f"admin's menu has no '{r.get('name')}' (sys_permission {r.get('id')}): grant it to the admin role and give it a url")

    paths = []
    for p in files:
        if not (p.endswith("Controller.java") and "/jeecg-module-" in p):
            continue
        s = jc.read(p)
        m = re.search(r"@RequestMapping\s*\(\s*(?:value\s*=\s*|path\s*=\s*)?\{?\s*\"([^\"]+)\"[^)]*\)\s*(?:@\w+(?:\([^)]*\))?\s*)*public\s+class", s)
        if not m:
            continue
        if re.search(r"@(?:GetMapping|RequestMapping)\s*\(\s*(?:value\s*=\s*|path\s*=\s*)?\"/list\"", s):
            paths.append((os.path.relpath(p, root), "/" + m.group(1).strip("/") + "/list"))
    if not paths:
        errs.append("no controller with a GET /list endpoint found in the module")
    for where, path in paths:
        st, d = call(f"{base}{path}?pageNo=1&pageSize=10", token)
        ok = st == 200 and isinstance(d, dict) and (d.get("success") is True or d.get("code") == 200)
        print(f"GET {path}: HTTP {st} {'ok' if ok else 'FAILED'}")
        if not ok:
            errs.append(f"GET {path} ({where}) failed on an empty table: HTTP {st} {str(d.get('message') if isinstance(d, dict) else d)[:300]}")
    # Every other query (reports, alerts, details): an answer like 「记录不存在」 is fine with made-up values, a failing SQL
    # statement is not.
    now = datetime.date.today()
    guess = lambda n: (now.strftime("%Y-%m") if "month" in n else str(now.year) if "year" in n else
                       now.isoformat() + (" 00:00:00" if "time" in n else "") if re.search(r"date|day|time|begin|start|end", n) else "1")
    for p in files:
        if not (p.endswith("Controller.java") and "/jeecg-module-" in p):
            continue
        s = jc.read(p)
        c = re.search(r"@RequestMapping\s*\(\s*(?:value\s*=\s*|path\s*=\s*)?\{?\s*\"([^\"]+)\"[^)]*\)\s*(?:@\w+(?:\([^)]*\))?\s*)*public\s+class", s)
        for m in re.finditer(r"@GetMapping\s*\(\s*(?:value\s*=\s*|path\s*=\s*)?\{?\s*\"([^\"]+)\"", s) if c else []:
            sub = m.group(1).strip("/")
            if sub == "list" or re.search(r"export|download|template", sub, re.I):
                continue
            head = s[m.end():].split("{\n", 1)[0][:1500]
            names = re.findall(r"@RequestParam\s*(?:\([^)]*\))?\s*(?:final\s+)?[\w<>\[\], ]+?\s(\w+)\s*[,)]", head)
            names = [(re.search(r"@RequestParam\s*\([^)]*?\"(\w+)\"[^)]*\)\s*[\w<>\[\], ]+?\s" + n + r"\b", head) or [0, n])[1] for n in names]
            q = urllib.parse.urlencode({n: guess(n.lower()) for n in names})
            path = "/" + c.group(1).strip("/") + "/" + re.sub(r"\{\w+\}", "1", sub)
            st, d = call(f"{base}{path}?{q}", token)
            msg = str(d.get("message") if isinstance(d, dict) else d)
            bad = st == 0 or re.search(r"SQLSyntaxError|Error querying database|BadSqlGrammar|doesn't exist|Unknown column|Invalid bound statement|NullPointer", msg)
            print(f"GET {path}?{q}: HTTP {st} {'FAILED' if bad else 'ok'}")
            if bad:
                errs.append(f"GET {path}?{q} ({os.path.relpath(p, root)}) failed: HTTP {st} {msg[:500]}")
    for e in errs:
        print(e)
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], sys.argv[2].rstrip("/")))
