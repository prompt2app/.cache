"""Check the metadata consumed by the packaging step, before the AI repair gate closes."""
import json
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile


def invalid_constant(_):
    raise ValueError("non-finite numbers are not valid JSON")


def check(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError("expected a regular file")
    raw = path.read_text(encoding="utf-8")
    text = raw.removeprefix(chr(0xFEFF))  # UTF-8 BOM
    # Only remove commas at a parser-confirmed closing delimiter. A regex on
    # the entire file could silently change user text containing ',]' or ',}'.
    for attempt in range(33):
        try:
            app = json.loads(text, parse_constant=invalid_constant)
            break
        except json.JSONDecodeError as error:
            # Python 3.12 reports the closing bracket; newer decoders point at the comma.
            pos = error.pos
            if text[pos:pos + 1] in ("]", "}"):
                pos = len(text[:pos].rstrip(" \r\n\t")) - 1
            if (attempt == 32 or pos <= 0 or text[pos:pos + 1] != ","
                    or not text[pos + 1:].lstrip(" \r\n\t").startswith(("]", "}"))
                    or text[:pos].rstrip().endswith(("[", "{", ",", ":"))):
                raise
            text = text[:pos] + text[pos + 1:]
    if not isinstance(app, dict) or not isinstance(app.get("name"), str) or not app["name"].strip():
        raise ValueError("expected a JSON object with a non-empty string name")
    if text != raw:
        # Only replace the original after the complete document validates.
        with NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as tmp:
            tmp.write(text)
        Path(tmp.name).replace(path)


if __name__ == "__main__":
    try:
        check(Path(sys.argv[1]))
    except (OSError, ValueError, RecursionError) as error:
        sys.exit(f"GATE FAILED: app.json: {error}. Fix the top-level app.json metadata, preserving the app's requirements.")
