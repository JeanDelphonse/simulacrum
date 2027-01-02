#!/usr/bin/env python3
"""Add the nav line wave script to SimiSI's public page templates.

Preview (changes nothing):  python add_nav_line_wave.py templates
Apply:                      python add_nav_line_wave.py templates --apply
Undo:                       python add_nav_line_wave.py templates --remove --apply
Skip more folders or files: python add_nav_line_wave.py templates --skip dashboard settings

Only templates with a closing </body> tag need the script. Pages that extend
a base layout get it from that layout, so they are not touched.
"""
import argparse
import re
import sys
from pathlib import Path

TAG = ("<script src=\"{{ url_for('static', filename='js/nav-line-wave.js') }}\" "
       "defer></script>").encode()
MARK = b"js/nav-line-wave.js"    # the text the tag contains, so a second --apply adds nothing
SKIP = ["admin", "email", "emails", "mail", "pdf"]
ONCE_PER_VISIT = False

def skipped(path, words):
    """True if a folder or file name contains one of the words as a whole word."""
    parts = re.split(r"[^a-z0-9]+", str(path.with_suffix("")).lower())
    return any(w.lower() in parts for w in words)


def main():
    ap = argparse.ArgumentParser(description="Add the nav line wave to public templates.")
    ap.add_argument("templates", type=Path, help="path to the templates folder")
    ap.add_argument("--apply", action="store_true", help="write the changes")
    ap.add_argument("--remove", action="store_true", help="take the script tag out again")
    ap.add_argument("--skip", nargs="*", default=[], help="extra folder or file words to skip")
    args = ap.parse_args()
    if not args.templates.is_dir():
        sys.exit(f"Folder not found: {args.templates}")

    words, changed = SKIP + args.skip, 0
    for path in sorted(args.templates.rglob("*.html")):
        name = path.relative_to(args.templates)
        data = path.read_bytes()          # bytes keep encoding and line endings intact
        if args.remove:
            new = re.sub(rb"[ \t]*" + re.escape(TAG) + rb"\r?\n?", b"", data)
            if new == data:
                continue
        else:
            ends = list(re.finditer(rb"[ \t]*</body\s*>", data, re.I))
            if not ends:
                continue
            if skipped(name, words):
                print(f"  skip     {name}")
                continue
            if MARK in data:
                print(f"  already  {name}")
                continue
            eol = b"\r\n" if b"\r\n" in data else b"\n"
            at = ends[-1].start()
            new = data[:at] + b"  " + TAG + eol + data[at:]
        changed += 1
        print(f"  {'remove' if args.remove else 'add':8} {name}")
        if args.apply:
            path.write_bytes(new)

    print(f"\n{changed} file(s) {'changed' if args.apply else 'would change'}.")
    if changed and not args.apply:
        print("Nothing was written. Add --apply to make these changes.")


if __name__ == "__main__":
    main()
