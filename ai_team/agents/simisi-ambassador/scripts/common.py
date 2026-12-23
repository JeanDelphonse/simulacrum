"""Small helpers shared by the SimiSI role scripts. Standard library only."""
import csv
import sys
from datetime import date, timedelta


def load(path, required, dates=(), numbers=()):
    """Read a CSV. Return (rows, problems). Stops if a required column is missing."""
    try:
        with open(path, newline="", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            cols = [c.strip() for c in (reader.fieldnames or [])]
            reader.fieldnames = cols
            raw = list(reader)
    except OSError as e:
        sys.exit(f"Cannot read {path}: {e}")
    missing = [c for c in required if c not in cols]
    if missing:
        sys.exit(f"{path}: missing column(s): {', '.join(missing)}. See the template in assets/.")
    rows, problems = [], []
    for n, r in enumerate(raw, start=2):
        r = {k: (v or "").strip() for k, v in r.items() if isinstance(k, str) and not isinstance(v, list)}
        if not any(r.values()):
            continue
        r["_row"] = n
        for c in dates:
            if r.get(c):
                try:
                    r[c] = date.fromisoformat(r[c])
                except ValueError:
                    problems.append(f"Row {n}: {c} '{r[c]}' is not a YYYY-MM-DD date; treated as blank")
                    r[c] = None
            else:
                r[c] = None
        for c in numbers:
            if r.get(c):
                try:
                    r[c] = float(r[c].replace(",", "").replace("$", ""))
                    if r[c] < 0:
                        problems.append(f"Row {n}: {c} is negative")
                except ValueError:
                    problems.append(f"Row {n}: {c} '{r[c]}' is not a number; treated as blank")
                    r[c] = None
            else:
                r[c] = None
        rows.append(r)
    if not rows:
        sys.exit(f"{path}: no data rows.")
    return rows, problems


def pct(n, d):
    return f"{100 * n / d:.1f}% ({n:g}/{d:g})" if d else "not available (no data)"


def table(headers, rows):
    out = ["| " + " | ".join(headers) + " |", "|" + " --- |" * len(headers)]
    out += ["| " + " | ".join("" if c is None else str(c) for c in r) + " |" for r in rows]
    return "\n".join(out)


def show_problems(problems):
    print("\n## Data problems\n")
    print("\n".join(f"- {p}" for p in problems) if problems else "None found.")


def business_days_after(start, n):
    """The date n business days (Mon-Fri) after start. Holidays are not considered."""
    d = start
    while n > 0:
        d += timedelta(days=1)
        if d.weekday() < 5:
            n -= 1
    return d


def as_of(value):
    return date.fromisoformat(value) if value else date.today()
