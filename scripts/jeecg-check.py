#!/usr/bin/env python3
"""Static checks of a JeecgBoot module project (the rules of agent/skills/jeecgboot/SKILL.md that need no database).

Usage:  jeecg-check.py <project dir>
Prints one line per problem (for the AI to fix) and exits 1 when there is any. Checks:
  - every jeecg-module-*/pom.xml uses JeecgBoot 3.9's coordinates (parent org.jeecgframework.boot3);
  - the menu SQL: a top menu with a url, pages whose component exists under jeecgboot-vue3/src/views, parents that
    exist, every @RequiresPermissions / v-auth code present as a button permission, every row granted to admin;
  - the Vue3 pages exist.
"""
import os
import re
import sys

SKIP = {"node_modules", "target", ".git", "dist", "uniapp", "jeecgboot-ref", "unpackage"}
ADMIN_ROLE_ID = "f6817f48af4fb3af11b9e8bf182f618b"


def walk(root):
    for dp, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP]
        for f in files:
            yield os.path.join(dp, f)


def read(p):
    with open(p, encoding="utf-8", errors="replace") as f:
        return f.read()


def strip_sql_comments(s):
    out, i, n, q = [], 0, len(s), None
    while i < n:
        c = s[i]
        if q:
            out.append(c)
            if c == q:
                if i + 1 < n and s[i + 1] == q:
                    out.append(s[i + 1]); i += 2; continue
                q = None
            elif c == "\\" and i + 1 < n:
                out.append(s[i + 1]); i += 2; continue
            i += 1
            continue
        if c in "'\"":
            q = c; out.append(c); i += 1; continue
        if s.startswith("--", i) or c == "#":
            j = s.find("\n", i); i = n if j < 0 else j; continue
        if s.startswith("/*", i):
            j = s.find("*/", i + 2); i = n if j < 0 else j + 2; continue
        out.append(c); i += 1
    return "".join(out)


def parse_values(text, i):
    """Tuples of a VALUES list starting at text[i]; returns (rows, end index). NULL -> None, NOW()/expr -> raw str."""
    rows, n = [], len(text)
    while i < n:
        while i < n and text[i] in " \t\r\n,":
            i += 1
        if i >= n or text[i] != "(":
            break
        i += 1
        row, cur, depth, q, quoted = [], [], 0, None, False
        while i < n:
            c = text[i]
            if q:
                if c == "\\" and i + 1 < n:
                    cur.append(text[i + 1]); i += 2; continue
                if c == q:
                    if i + 1 < n and text[i + 1] == q:
                        cur.append(q); i += 2; continue
                    q = None; i += 1; continue
                cur.append(c); i += 1; continue
            if c in "'\"":
                if not "".join(cur).strip():
                    cur = []  # the space after a comma is not part of a quoted value
                q = c; quoted = True; i += 1; continue
            if c == "(":
                depth += 1; cur.append(c); i += 1; continue
            if c == ")" and depth:
                depth -= 1; cur.append(c); i += 1; continue
            if c in ",)" and depth == 0:
                v = "".join(cur) if quoted else "".join(cur).strip()
                row.append(None if (not quoted and v.upper() == "NULL") else v)
                cur, quoted = [], False
                i += 1
                if c == ")":
                    break
                continue
            if quoted and c.isspace():
                i += 1; continue  # nor is the space before the next comma
            cur.append(c); i += 1
        rows.append(row)
    return rows, i


def split_sql_list(s):
    parts, cur, depth, q = [], [], 0, None
    i, n = 0, len(s)
    while i < n:
        c = s[i]
        if q:
            cur.append(c)
            if c == "\\" and i + 1 < n:
                cur.append(s[i + 1]); i += 2; continue
            if c == q:
                q = None
            i += 1; continue
        if c in "'\"":
            q = c; cur.append(c)
        elif c == "(":
            depth += 1; cur.append(c)
        elif c == ")" and depth:
            depth -= 1; cur.append(c)
        elif c == "," and depth == 0:
            parts.append("".join(cur).strip()); cur = []
        else:
            cur.append(c)
        i += 1
    if cur or parts:
        parts.append("".join(cur).strip())
    return [p for p in parts if p]


def inserts(sql, table):
    """[{col: value}] of every INSERT INTO <table> (cols) VALUES … in the SQL."""
    out = []
    for m in re.finditer(r"INSERT\s+(?:IGNORE\s+)?INTO\s+`?" + table + r"`?\s*\(([^)]*)\)\s*VALUES\s*", sql, re.I):
        cols = [c.strip().strip("`").lower() for c in m.group(1).split(",")]
        rows, _ = parse_values(sql, m.end())
        for r in rows:
            if len(r) == len(cols):
                out.append(dict(zip(cols, r)))
    return out


def main(root):
    errs = []
    root = os.path.abspath(root)
    files = list(walk(root))
    rel = lambda p: os.path.relpath(p, root)

    poms = [p for p in files if re.search(r"/jeecg-module-[^/]+/pom\.xml$", p)]
    if not poms:
        print("No JeecgBoot module found: there must be jeecg-boot/jeecg-boot-module/jeecg-module-<slug>/pom.xml")
        return 1
    for p in poms:
        s = read(p)
        par = re.search(r"<parent>(.*?)</parent>", s, re.S)
        if not par or "org.jeecgframework.boot3" not in par.group(1):
            errs.append(f"{rel(p)}: the <parent> must be groupId org.jeecgframework.boot3, artifactId jeecg-boot-module, version 3.9.6 (copy jeecg-module-demo/pom.xml)")
        if re.search(r"<groupId>org\.jeecgframework\.boot</groupId>", s):
            errs.append(f"{rel(p)}: JeecgBoot 3.9 artifacts use groupId org.jeecgframework.boot3, not org.jeecgframework.boot")

    java = [p for p in files if p.endswith(".java") and "/jeecg-module-" in p]
    codes = {}
    uses_api = False
    for p in java:
        s = read(p)
        if "org.jeecg.common.system.api" in s:
            uses_api = True
        if re.search(r"import\s+javax\.servlet", s):
            errs.append(f"{rel(p)}: use jakarta.servlet, not javax.servlet (JeecgBoot 3.9 is Spring Boot 4)")
        for m in re.finditer(r"@RequiresPermissions\s*\(\s*(?:value\s*=\s*)?(\{[^}]*\}|\"[^\"]*\")", s):
            for c in re.findall(r"\"([^\"]+)\"", m.group(1)):
                codes.setdefault(c, rel(p))
    if uses_api and not any("jeecg-system-local-api" in read(p) for p in poms):
        errs.append("the Java code uses org.jeecg.common.system.api (ISysBaseAPI…) but no module pom.xml depends on org.jeecgframework.boot3:jeecg-system-local-api")

    views_roots = sorted({p.split("/src/views/")[0] + "/src/views" for p in files if "/jeecgboot-vue3/src/views/" in p})
    vues = [p for p in files if "/jeecgboot-vue3/src/views/" in p and p.endswith(".vue")]
    if not vues:
        errs.append("no Vue3 pages: put them in jeecgboot-vue3/src/views/<slug>/<entity>/ (List.vue, .data.ts, .api.ts, components/Modal.vue)")
    vauth = {}
    for p in vues:
        for c in re.findall(r"v-auth\s*=\s*\"'([^']+)'\"", read(p)):
            vauth.setdefault(c, rel(p))
        for c in re.findall(r"auth\s*:\s*'([^']+:[^']+)'", read(p)):
            vauth.setdefault(c, rel(p))

    sqls = [p for p in files if p.endswith(".sql")]
    sql = "\n".join(strip_sql_comments(read(p)) for p in sqls)
    perms = inserts(sql, "sys_permission")
    if not perms:
        errs.append("no menu SQL: INSERT INTO sys_permission rows (top menu, one menu per page, button permissions) are missing")
    ids = {r.get("id") for r in perms}
    perm_codes = {r.get("perms") for r in perms if r.get("perms")}
    tops = [r for r in perms if not r.get("parent_id")]
    for r in perms:
        rid, mt = r.get("id"), str(r.get("menu_type") or "").strip()
        if not r.get("parent_id"):
            if not (r.get("url") or "").strip():
                errs.append(f"sys_permission {rid}: a top-level menu (parent_id NULL) must have a url (e.g. '/<slug>'); a NULL url breaks JeecgBoot's whole menu")
        elif r.get("parent_id") not in ids and not re.fullmatch(r"[0-9a-f]{32}|\d+", r.get("parent_id") or ""):
            errs.append(f"sys_permission {rid}: parent_id '{r.get('parent_id')}' is not one of the inserted rows")
        comp = (r.get("component") or "").strip()
        if mt in ("0", "1") and comp and not comp.startswith("layouts/") and views_roots:
            c = comp.lstrip("/").removeprefix("views/").removesuffix(".vue")
            if not any(os.path.isfile(os.path.join(vr, c + ".vue")) or os.path.isfile(os.path.join(vr, c, "index.vue")) for vr in views_roots):
                errs.append(f"sys_permission {rid}: component '{comp}' has no file jeecgboot-vue3/src/views/{c}.vue")
        if mt in ("0", "1") and not comp:
            errs.append(f"sys_permission {rid}: a menu needs a component (layouts/default/index for a folder, the view path for a page)")
    if perms and not tops:
        errs.append("sys_permission: no top-level menu (a row with parent_id NULL, menu_type 0, url '/<slug>', component layouts/default/index)")
    for c, where in sorted(codes.items()):
        if c not in perm_codes:
            errs.append(f"permission code '{c}' ({where}, @RequiresPermissions) has no sys_permission row (menu_type 2, perms '{c}'): admin would get 403")
    for c, where in sorted(vauth.items()):
        if c not in perm_codes:
            errs.append(f"permission code '{c}' ({where}, v-auth) has no sys_permission row (menu_type 2, perms '{c}'): the button would never show")

    grants = inserts(sql, "sys_role_permission")
    granted = {g.get("permission_id") for g in grants if g.get("role_id") == ADMIN_ROLE_ID}
    by_role_code = re.search(r"INSERT\s+(?:IGNORE\s+)?INTO\s+`?sys_role_permission`?.*?role_code\s*=\s*'admin'", sql, re.I | re.S)
    if perms and not by_role_code:
        missing = [i for i in ids if i not in granted]
        if missing:
            errs.append(f"{len(missing)} sys_permission rows are not granted to the admin role (sys_role_permission, role_id '{ADMIN_ROLE_ID}' or SELECT … JOIN sys_role r ON r.role_code = 'admin'), e.g. {', '.join(sorted(missing)[:5])}")

    for m in re.finditer(r"INSERT\s+(?:IGNORE\s+)?INTO\s+`?sys_role_permission`?\s*\(([^)]*)\)\s*SELECT\s+(.*?)\s+FROM\b", sql, re.I | re.S):
        cols = split_sql_list(m.group(1))
        exprs = split_sql_list(m.group(2))
        if len(cols) != len(exprs):
            errs.append(f"sys_role_permission INSERT...SELECT has {len(cols)} columns ({', '.join(cols)}) but SELECT returns {len(exprs)} expressions")
        if exprs and re.search(r"\bUUID\s*\(\s*\)", exprs[0], re.I):
            errs.append("sys_role_permission INSERT...SELECT uses UUID() for id: MySQL 8 may constant-fold UUID() across rows and fail with Duplicate entry; use MD5(CONCAT(r.id, ':', p.id)) instead")

    # Tables the queries name: one of the module's own (same first word as a table it creates) must be created by its SQL.
    made = {t.lower() for t in re.findall(r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?`?(\w+)`?", sql, re.I)}
    heads = {t.split("_")[0] + "_" for t in made if "_" in t}
    for p in files:
        if "/jeecg-module-" not in p or not p.endswith((".java", ".xml")):
            continue
        s = read(p)
        if p.endswith(".java"):
            texts = [t.strip('"') for t in re.findall(r'"""[\s\S]*?"""|"(?:[^"\\\n]|\\.)*"', s)]
        else:
            texts = [s] if "<mapper" in s else []
        used = {t.lower() for x in texts for t in re.findall(r"\b(?:FROM|JOIN|INTO|UPDATE)\s+`?(\w+)`?", x, re.I)}
        used |= {t.lower() for t in re.findall(r"@TableName\s*\(\s*(?:value\s*=\s*)?\"(\w+)\"", s)}
        for t in sorted(used - made):
            if any(t.startswith(h) for h in heads):
                errs.append(f"{rel(p)}: uses the table {t}, which no SQL file creates (tables: {', '.join(sorted(made))})")

    for e in errs:
        print(e)
    if not errs:
        print(f"jeecg static check OK: {len(poms)} module(s), {len(java)} java files, {len(vues)} vue pages, {len(perms)} menu rows, {len(codes)} permission codes")
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "."))
