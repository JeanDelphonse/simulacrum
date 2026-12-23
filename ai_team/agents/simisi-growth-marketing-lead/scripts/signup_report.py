#!/usr/bin/env python3
"""Weekly signups by channel, handoff rate and cost per signup.

Usage: python3 signup_report.py signups.csv [--goal 1000]
Columns: week_start (a Monday, YYYY-MM-DD), channel, visitors, signups, activated, spend
"""
import argparse
from collections import defaultdict
from datetime import timedelta
from common import load, pct, show_problems, table


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("file")
    p.add_argument("--goal", type=int, default=1000, help="total user goal (careers page: 1,000)")
    a = p.parse_args()
    nums = ("visitors", "signups", "activated", "spend")
    rows, bad = load(a.file, ("week_start", "channel") + nums, ("week_start",), nums)
    # A column blank in every row is not recorded: say so once, and never treat it as 0.
    unknown = {k for k in ("visitors", "spend") if rows and all(r[k] is None for r in rows)}
    bad += [f"{k} is not recorded for any row, so it is shown as not available" for k in sorted(unknown)]
    data, seen = defaultdict(lambda: defaultdict(float)), set()
    weekly = defaultdict(float)
    for r in rows:
        n, w, c = r["_row"], r["week_start"], r["channel"].lower()
        if not w or not c or r["signups"] is None:
            bad.append(f"Row {n}: skipped, needs week_start, channel and signups")
            continue
        if w.weekday():
            bad.append(f"Row {n}: {w} is not a Monday")
        if (w, c) in seen:
            bad.append(f"Row {n}: second row for {c} in week {w}; both were added")
        seen.add((w, c))
        if r["visitors"] is not None and r["signups"] > r["visitors"]:
            bad.append(f"Row {n}: more signups than visitors")
        if r["activated"] is not None and r["activated"] > r["signups"]:
            bad.append(f"Row {n}: more activated than signups")
        weekly[w] += r["signups"]
        for k in nums:
            if r[k] is None and k not in unknown:
                bad.append(f"Row {n}: {k} is blank, counted as 0")
            data[(w, c)][k] += r[k] or 0
    if not weekly:
        raise SystemExit("No usable rows.")
    weeks = sorted(weekly)
    last, prev = weeks[-1], weeks[-1] - timedelta(days=7)
    d = weeks[0]
    while d < last:
        if d not in weekly:
            bad.append(f"No rows for week {d}")
        d += timedelta(days=7)
    total = sum(weekly.values())
    print(f"# Signup report, week of {last}\n")
    print(f"**New free signups this week: {weekly[last]:g}** (previous week: "
          f"{format(weekly[prev], 'g') if prev in weekly else 'not available'}). Total in file: {total:g} of {a.goal:,}.\n")
    out = []
    for c in sorted({c for _, c in data}, key=lambda c: -data[(last, c)]["signups"] if (last, c) in data else 0):
        x = data[(last, c)] if (last, c) in data else defaultdict(float)
        y = f"{data[(prev, c)]['signups']:g}" if (prev, c) in data else "n/a"
        cost = "not available" if "spend" in unknown else (f"${x['spend'] / x['signups']:.2f}" if x["signups"] and x["spend"] else ("no signups" if x["spend"] else "organic"))
        out.append([c, f"{x['signups']:g}", y, pct(x["signups"], weekly[last]),
                    "not available" if "visitors" in unknown else pct(x["signups"], x["visitors"]), pct(x["activated"], x["signups"]), cost])
    print(table(["Channel", "Signups", "Prev", "Share", "Visitor to signup", "Signup to activated", "Cost per signup"], out))
    recent = [weekly[w] for w in weeks[-4:]]
    pace, left = sum(recent) / len(recent), max(0, a.goal - total)
    print(f"\nAverage of the last {len(recent)} week(s) with data: {pace:.1f} signups a week. "
          + (f"At that pace the remaining {left:g} would take about {left / pace:.0f} weeks (estimate)." if pace and left else ""))
    print("\nRecent signups may not have had time to activate, so treat this week's activated rate as provisional.")
    show_problems(bad)


if __name__ == "__main__":
    main()
