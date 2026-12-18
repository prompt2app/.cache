#!/usr/bin/env python3
"""完整工程: merge the JeecgBoot module of an app into the official JeecgBoot source tree.

Usage:  jeecg-full.py [--strict] <source.zip | project dir> <jeecgboot dir> <out dir>
  <source.zip>      the app's source zip (<slug>/… inside), or the project directory itself
  --strict          no repairs (no added jeecg-system-local-api, no menu fix SQL): the factory's check uses this, so
                    what is tested is what the AI wrote
  <jeecgboot dir>   an unpacked official JeecgBoot release (holds jeecg-boot/ and jeecgboot-vue3/)
  <out dir>         gets <slug>-jeecgboot/ (the merged project) and meta.json {slug, version, modules, views, sql}

The module goes where JeecgBoot keeps its own business modules (jeecg-boot/jeecg-boot-module/<name>, like
jeecg-module-demo), with its pom's parent and JeecgBoot group ids set to this JeecgBoot's own, listed in
jeecg-boot-module/pom.xml and added as a dependency of jeecg-system-start. The Vue3 pages go to
jeecgboot-vue3/src/views/, the SQL to jeecg-boot/db/<slug>/, the app's README and docs to <slug>-docs/.
"""
import json
import os
import re
import shutil
import sys
import zipfile


def die(msg):
    print(f"::error::{msg}")
    sys.exit(1)


def read(p):
    with open(p, encoding="utf-8") as f:
        return f.read()


def write(p, s):
    with open(p, "w", encoding="utf-8") as f:
        f.write(s)


def _split_sql_list(s):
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


def repair_role_permission_sql(text):
    """Fix two legacy SQL bugs in INSERT INTO sys_role_permission ... SELECT statements:
    1) column count mismatch (e.g. 6 columns listed with only 3 SELECT expressions);
    2) REPLACE(UUID(), '-', '') / UUID() in SELECT (can be constant-folded by MySQL 8 -> Duplicate PK).
    """
    pat = re.compile(
        r"(INSERT\s+(?:IGNORE\s+)?INTO\s+`?sys_role_permission`?\s*)\(([^)]*)\)(\s*SELECT\s+)(.*?)(\s+FROM\b)",
        re.I | re.S,
    )

    def repl(m):
        prefix, col_str, sel_kw, sel_str, from_kw = m.groups()
        cols = _split_sql_list(col_str)
        exprs = _split_sql_list(sel_str)
        if len(cols) > len(exprs) and len(exprs) >= 3:
            col_names = [c.strip("`").lower() for c in cols[:len(exprs)]]
            if col_names[:3] == ["id", "role_id", "permission_id"]:
                cols = cols[:len(exprs)]
        if len(exprs) >= 3 and re.search(r"\bUUID\s*\(\s*\)", exprs[0], re.I):
            exprs[0] = f"MD5(CONCAT({exprs[1]}, ':', {exprs[2]}))"
        return f"{prefix}({', '.join(cols)}){sel_kw}{', '.join(exprs)}{from_kw}"

    return pat.sub(repl, text)


def main(src_zip, jb, out, strict=False):
    work = os.path.join(out, "_src")
    shutil.rmtree(work, ignore_errors=True)
    if os.path.isdir(src_zip):
        app = os.path.abspath(src_zip)
        try:
            slug = re.sub(r"[^a-z0-9-]", "", str(json.loads(read(os.path.join(app, "app.json"))).get("slug") or "").lower()) or "app"
        except (OSError, ValueError):
            slug = "app"
    else:
        with zipfile.ZipFile(src_zip) as z:
            for n in z.namelist():
                if n.startswith("/") or ".." in n.split("/"):
                    die(f"unsafe path in the source zip: {n}")
            z.extractall(work)
        tops = [d for d in os.listdir(work) if os.path.isdir(os.path.join(work, d))]
        if len(tops) != 1:
            die("the source zip should hold one top folder")
        slug = tops[0]
        app = os.path.join(work, slug)
    version = ""
    try:
        version = str(json.loads(read(os.path.join(app, "app.json"))).get("version") or "")
    except (OSError, ValueError):
        pass

    root_pom = read(os.path.join(jb, "jeecg-boot", "pom.xml"))
    m = re.search(r"<groupId>([^<]+)</groupId>\s*<artifactId>jeecg-boot-parent</artifactId>\s*<version>([^<]+)</version>", root_pom)
    if not m:
        die("not a JeecgBoot source tree (jeecg-boot/pom.xml has no jeecg-boot-parent)")
    group, jb_version = m.group(1), m.group(2)

    dest = os.path.join(out, f"{slug}-jeecgboot")
    shutil.rmtree(dest, ignore_errors=True)
    shutil.copytree(jb, dest, symlinks=False)
    mod_parent = os.path.join(dest, "jeecg-boot", "jeecg-boot-module")
    start_pom_path = os.path.join(dest, "jeecg-boot", "jeecg-module-system", "jeecg-system-start", "pom.xml")

    # Backend modules: every folder named jeecg-module-* with a pom.xml, wherever the app keeps it.
    modules = []
    for dirpath, dirs, files in os.walk(app):
        dirs[:] = [d for d in dirs if d not in ("node_modules", "target", ".git", "uniapp", "jeecgboot-ref")]
        name = os.path.basename(dirpath)
        if name.startswith("jeecg-module-") and "pom.xml" in files:
            if name in modules or os.path.exists(os.path.join(mod_parent, name)):
                die(f"module {name} clashes with one of JeecgBoot's own")
            shutil.copytree(dirpath, os.path.join(mod_parent, name))
            modules.append(name)
            dirs[:] = []
    if not modules:
        die("the app has no JeecgBoot module (no jeecg-module-*/pom.xml)")

    for name in modules:
        p = os.path.join(mod_parent, name, "pom.xml")
        s = read(p)
        parent = f"<parent>\n        <groupId>{group}</groupId>\n        <artifactId>jeecg-boot-module</artifactId>\n        <version>{jb_version}</version>\n    </parent>"
        if re.search(r"<parent>.*?</parent>", s, re.S):
            s = re.sub(r"<parent>.*?</parent>", parent, s, count=1, flags=re.S)
        else:
            s = s.replace("<modelVersion>4.0.0</modelVersion>", "<modelVersion>4.0.0</modelVersion>\n    " + parent, 1)
        # JeecgBoot's own artifacts under this release's group id (3.9 moved to org.jeecgframework.boot3).
        s = re.sub(r"<groupId>org\.jeecgframework\.boot3?</groupId>", f"<groupId>{group}</groupId>", s)
        # The module's own groupId / version come from the parent.
        head = s.split("<dependencies>")[0]
        head2 = re.sub(r"(</parent>.*?)<groupId>[^<]*</groupId>\s*", r"\1", head, count=1, flags=re.S)
        head2 = re.sub(r"(</parent>.*?<artifactId>[^<]*</artifactId>\s*)<version>[^<]*</version>\s*", r"\1", head2, count=1, flags=re.S)
        s = s.replace(head, head2, 1)
        # ISysBaseAPI and the other system APIs come from jeecg-system-local-api (as in jeecg-boot-module-airag).
        uses_api = False
        for dp, _, fs in os.walk(os.path.join(mod_parent, name, "src")):
            for f in fs:
                if f.endswith(".java") and "org.jeecg.common.system.api" in read(os.path.join(dp, f)):
                    uses_api = True
        if uses_api and "jeecg-system-local-api" not in s and not strict:
            dep = f"<dependency>\n            <groupId>{group}</groupId>\n            <artifactId>jeecg-system-local-api</artifactId>\n        </dependency>\n        "
            s = re.sub(r"(<dependencies>\s*)", r"\1" + dep, s, count=1) if "<dependencies>" in s else s.replace("</project>", f"    <dependencies>\n        {dep}</dependencies>\n</project>")
        write(p, s)

    agg = os.path.join(mod_parent, "pom.xml")
    s = read(agg)
    add = "".join(f"\n        <module>{n}</module>" for n in modules)
    s, k = re.subn(r"(<modules>)", r"\1" + add, s, count=1)
    if not k:
        die("jeecg-boot-module/pom.xml has no <modules>")
    write(agg, s)

    s = read(start_pom_path)
    deps = "".join(
        f"\n        <dependency>\n            <groupId>{group}</groupId>\n            <artifactId>{n}</artifactId>\n            <version>${{jeecgboot.version}}</version>\n        </dependency>"
        for n in modules)
    s, k = re.subn(r"(<dependencies>)", r"\1" + deps, s, count=1)
    if not k:
        die("jeecg-system-start/pom.xml has no <dependencies>")
    write(start_pom_path, s)

    # Vue3 pages: <anything>/jeecgboot-vue3/src/views/<x>/ -> jeecgboot-vue3/src/views/<x>/
    views = []
    for dirpath, dirs, files in os.walk(app):
        dirs[:] = [d for d in dirs if d not in ("node_modules", "dist", ".git")]
        if dirpath.replace(os.sep, "/").endswith("jeecgboot-vue3/src/views"):
            for d in sorted(dirs):
                target = os.path.join(dest, "jeecgboot-vue3", "src", "views", d)
                if os.path.exists(target):
                    die(f"views/{d} clashes with one of JeecgBoot's own pages")
                shutil.copytree(os.path.join(dirpath, d), target)
                views.append(d)
            dirs[:] = []

    # SQL: every .sql of the app (outside the uni-app demo) -> jeecg-boot/db/<slug>/
    sql_dir = os.path.join(dest, "jeecg-boot", "db", slug)
    sqls = []
    for dirpath, dirs, files in os.walk(app):
        dirs[:] = [d for d in dirs if d not in ("node_modules", "uniapp", ".git", "target")]
        for f in sorted(files):
            if f.endswith(".sql"):
                os.makedirs(sql_dir, exist_ok=True)
                rel = os.path.relpath(os.path.join(dirpath, f), app).replace(os.sep, "/")
                name = f if f not in sqls else rel.replace("/", "_")
                dst_sql = os.path.join(sql_dir, name)
                if strict:
                    shutil.copy2(os.path.join(dirpath, f), dst_sql)
                else:
                    write(dst_sql, repair_role_permission_sql(read(os.path.join(dirpath, f))))
                sqls.append(name)

    # Menu fixes the AI's SQL may miss, so the pages show for admin right after the scripts run: a top-level menu
    # needs a route (url) and the default layout, and every menu row is granted to the admin role.
    perm_ids, firsts = [], {}
    for f in sqls:
        text = read(os.path.join(sql_dir, f))
        for m in re.finditer(r"INSERT\s+INTO\s+`?sys_permission`?\s*\([^)]*\)\s*VALUES(.*?);\s*$", text, re.S | re.I | re.M):
            for t in re.finditer(r"\(\s*'([^']{1,64})'", m.group(1)):
                if t.group(1) not in perm_ids:
                    perm_ids.append(t.group(1))
            for u in re.findall(r"'/([A-Za-z0-9_-]+)/[A-Za-z0-9_/-]+'", m.group(1)):
                firsts[u] = firsts.get(u, 0) + 1
    if perm_ids and not strict:
        ids = ",".join("'" + i.replace("'", "") + "'" for i in perm_ids)
        top = "/" + (max(firsts, key=firsts.get) if firsts else slug)
        fix = f"""-- prompt2app：补齐菜单并授权给 admin 角色（在本目录其他脚本之后执行，可重复执行）
USE `jeecg-boot`;
UPDATE sys_permission SET url = '{top}', component = 'layouts/default/index'
 WHERE id IN ({ids}) AND (parent_id IS NULL OR parent_id = '') AND (url IS NULL OR url = '');
INSERT INTO sys_role_permission (id, role_id, permission_id)
SELECT MD5(CONCAT(r.id, ':', p.id)), r.id, p.id FROM sys_permission p JOIN sys_role r ON r.role_code = 'admin'
 WHERE p.id IN ({ids})
   AND NOT EXISTS (SELECT 1 FROM sys_role_permission x WHERE x.role_id = r.id AND x.permission_id = p.id);
"""
        write(os.path.join(sql_dir, "zz_admin_menu_fix.sql"), fix)
        sqls.append("zz_admin_menu_fix.sql")

    docs = os.path.join(dest, f"{slug}-docs")
    os.makedirs(docs, exist_ok=True)
    for f in ("README.md", "CHANGELOG.md", "LICENSE"):
        if os.path.isfile(os.path.join(app, f)):
            shutil.copy2(os.path.join(app, f), os.path.join(docs, f))
    if os.path.isdir(os.path.join(app, "docs")):
        shutil.copytree(os.path.join(app, "docs"), os.path.join(docs, "docs"))

    base_sql = sorted(f for f in os.listdir(os.path.join(dest, "jeecg-boot", "db")) if f.startswith("jeecgboot-mysql") and f.endswith(".sql"))
    write(os.path.join(dest, f"START-{slug}.md"), f"""# {slug}：完整 JeecgBoot 工程

这是官方 JeecgBoot {jb_version} 源码，已经合入本系统：

- 后端模块：{", ".join(f"`jeecg-boot/jeecg-boot-module/{n}`" for n in modules)}（已加进 `jeecg-boot-module/pom.xml` 的模块列表和 `jeecg-system-start` 的依赖）
- 前端页面：{", ".join(f"`jeecgboot-vue3/src/views/{v}`" for v in views) or "（无）"}
- SQL：`jeecg-boot/db/{slug}/`（{", ".join(sqls) or "无"}）
- 本系统的说明文档：`{slug}-docs/`

## 启动步骤

> 提示：Windows 解压建议解压到较短目录（如 `D:\\jb`），避免超出 Windows 260 字符路径限制。

1. 准备 MySQL 5.7+ / 8.0 和 Redis，新建数据库 `jeecg-boot`（utf8mb4）。
2. 先执行 JeecgBoot 自带的初始化脚本 `jeecg-boot/db/{base_sql[0] if base_sql else "jeecgboot-mysql-5.7.sql"}`，再按顺序执行 `jeecg-boot/db/{slug}/` 里本系统的脚本：{" → ".join(f"`{x}`" for x in sqls)}（建表、字典、菜单和权限；最后一个把菜单授权给 admin 角色）。
3. 后端（JDK 17 + Maven）：按需修改 `jeecg-boot/jeecg-module-system/jeecg-system-start/src/main/resources/application-dev.yml` 里的数据库和 Redis 地址，然后在 `jeecg-boot/` 下执行 `mvn clean install -DskipTests`，运行 `jeecg-system-start` 的 `JeecgSystemApplication`。
4. 前端（Node 20 + pnpm）：在 `jeecgboot-vue3/` 下执行 `pnpm install`，再执行 `pnpm dev`。
5. 用 JeecgBoot 默认管理员登录（admin / 123456，上线前务必修改），菜单里就能看到本系统；其他角色要在「角色管理」里授权菜单。

JeecgBoot 的通用说明见根目录 `README.md`，本系统的详细说明见 `{slug}-docs/`。
""")
    write(os.path.join(out, "meta.json"), json.dumps({"slug": slug, "version": version, "jeecgboot": jb_version, "modules": modules, "views": views, "sql": sqls}, ensure_ascii=False))
    shutil.rmtree(work, ignore_errors=True)
    print(json.dumps({"slug": slug, "modules": modules, "views": views, "sql": sqls}, ensure_ascii=False))


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if a != "--strict"]
    if len(args) != 3:
        die("usage: jeecg-full.py [--strict] <source.zip | project dir> <jeecgboot dir> <out dir>")
    main(*args, strict="--strict" in sys.argv[1:])
