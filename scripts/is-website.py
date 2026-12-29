#!/usr/bin/env python3
"""Exit 0 when the project is a website made in one of the site styles (agent/CLAUDE.md "Websites"): its request or README
names the style. Those have their own look rounds (scripts/site-look.sh); every other new app is checked before delivery
by scripts/review-fix.py.

  is-website.py <project dir>"""
import pathlib
import re
import sys

NAMES = ("大图沉浸|杂志画报|科技产品|稳重企业|温馨小店|极简留白|暗色高级|活力撞色|Full-bleed photo|Magazine|Tech product|Corporate|Cozy shop|"
         "Minimal|Dark luxury|Color pop|写真メイン|マガジン|テックプロダクト|コーポレート|ぬくもりショップ|ミニマル|ダークラグジュアリー|カラーポップ|"
         "site-(?:photo|magazine|tech|company|shop|minimal|luxury|pop)")


def is_website(work):
    text = ""
    for name in ("REQUEST.md", "README.md", "uniapp/README.md"):
        p = pathlib.Path(work, name)
        if p.is_file():
            text += p.read_text(encoding="utf-8", errors="replace") + "\n"
    return bool(re.search(r"(?:界面主题|UI theme|UIテーマ)\W{0,6}(?:" + NAMES + ")", text))


if __name__ == "__main__":
    sys.exit(0 if is_website(sys.argv[1]) else 1)
