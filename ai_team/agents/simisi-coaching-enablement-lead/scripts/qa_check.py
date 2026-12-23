#!/usr/bin/env python3
"""Check a text or Markdown draft against SimiSI's publishing rules.

Usage: python3 qa_check.py draft.md --type article|page|email|campaign|proposal|ambassador
Exit code: 0 = no FAIL, 1 = at least one FAIL.
It finds common slips. It cannot tell whether a claim is true.
"""
import argparse
import re
import sys

PROMISE = re.compile(
    r"\b(guarantee[ds]?|risk[- ]free|get rich|will (?:earn|make|generate) (?:you |up to )?\$?\d|"
    r"you(?:'ll| will) (?:definitely|certainly|always)|financial freedom|quit your job|"
    r"(?:will|guaranteed to) (?:get|land|find) (?:you )?(?:a |the )?(?:job|funding|investors?))\b", re.I)
NEGATED = re.compile(r"\b(no|not|never|without|isn't|aren't|cannot|can't|don't|doesn't)\b[^.!?]{0,40}$", re.I)
PRODUCT = re.compile(r"\b(simulation|seat|founder track|venture|transition package|full plan|simisi)\b", re.I)
MONEY = re.compile(r"\$\s?\d[\d,.]*\s?[kKmMbB]?")
STAT = re.compile(r"\d[\d,.]*\s?(?:%|percent\b|million\b|billion\b)|\$\s?\d|\b\d{1,3}(?:,\d{3})+\b", re.I)
LINK = re.compile(r"\]\(https?://[^)]+\)|https?://\S+|\[\^\w+\]")
MONEY_TOPIC = re.compile(r"\b(income|earn(?:s|ings?)?|invest(?:ing|ment)?|wealth|tax(?:es)?|revenue|salary)\b", re.I)
DISCLAIMER = re.compile(r"not\b[^.]{0,40}\bfinancial\b[^.]{0,40}\badvice", re.I)
PLACEHOLDER = re.compile(r"\{\{.*?\}\}|\b(?:TODO|TBD|XXX|lorem ipsum)\b|\[(?![ xX]\]|\^)[^\]\n]{2,60}\](?![(\[:])")


def check(text, kind, min_sources):
    out = []

    def add(level, line, msg):
        out.append((level, line, msg))

    lines = text.split("\n")
    for n, line in enumerate(lines, 1):
        for m in re.finditer(r"simulacrum\w*(?:\.io)?", line, re.I):
            add("FAIL", n, f"Old brand name '{m.group()}': use SimiSI / simisi.io")
        for m in PLACEHOLDER.finditer(line):
            add("FAIL", n, f"Placeholder left in: {m.group()}")
        for m in PROMISE.finditer(line):
            if not NEGATED.search(line[:m.start()]):
                add("FAIL", n, f"Reads as a promise: '{m.group()}'")
        for s in re.split(r"(?<=[.!?])\s+", line):
            if MONEY.search(s) and PRODUCT.search(s):
                add("WARN" if kind == "proposal" else "FAIL", n,
                    "Dollar amount next to a SimiSI product. "
                    + ("Confirm the approved rate and its source" if kind == "proposal"
                       else "Point to the live price instead (Admin → Pricing)"))

    # Statistics need a source in the same paragraph (tables: same block or the line after it)
    blocks, start, buf = [], 1, []
    for n, line in enumerate(lines + [""], 1):
        if line.strip():
            if not buf:
                start = n
            buf.append(line)
        elif buf:
            blocks.append((start, "\n".join(buf)))
            buf = []
    for i, (n, b) in enumerate(blocks):
        near = b + ("\n" + blocks[i + 1][1] if b.lstrip().startswith("|") and i + 1 < len(blocks) else "")
        if STAT.search(b) and not LINK.search(near):
            add("FAIL" if kind == "article" else "WARN", n, f"Figure with no source link: {b[:70]!r}")

    if MONEY_TOPIC.search(text) and not DISCLAIMER.search(text):
        add("FAIL" if kind in ("article", "page") else "WARN", 0,
            "Money topic with no 'not financial, legal or tax advice' line")
    if kind == "article":
        hosts = {h.lower().removeprefix("www.") for h in re.findall(r"https?://([^/\s)]+)", text)}
        outside = {h for h in hosts if not h.endswith(("simisi.io", "amazon.com"))}
        if len(outside) < min_sources:
            add("FAIL", 0, f"{len(outside)} independent source site(s); need {min_sources}")
    if kind == "campaign" and not re.search(r"unsubscribe|opt[- ]out", text, re.I):
        add("FAIL", 0, "Bulk email with no unsubscribe line")
    if kind == "ambassador" and not re.search(r"\b(commission|paid|compensated)\b", text, re.I):
        add("FAIL", 0, "Ambassador message does not disclose the commission")
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("file")
    p.add_argument("--type", default="page",
                   choices=["article", "page", "email", "campaign", "proposal", "ambassador"])
    p.add_argument("--min-sources", type=int, default=3, help="independent sites an article must cite")
    a = p.parse_args()
    with open(a.file, encoding="utf-8") as f:
        found = check(f.read(), a.type, a.min_sources)
    for level, line, msg in sorted(found, key=lambda x: (x[0], x[1])):
        print(f"{level}  {'line ' + str(line) if line else 'whole text'}: {msg}")
    fails = sum(x[0] == "FAIL" for x in found)
    print(f"\n{fails} FAIL, {len(found) - fails} WARN")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
