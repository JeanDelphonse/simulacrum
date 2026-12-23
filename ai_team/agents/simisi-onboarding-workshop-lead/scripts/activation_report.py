#!/usr/bin/env python3
"""Onboarding funnel, activation rate, time to activation, and who is stuck where.

Usage: python3 activation_report.py users.csv [--as-of YYYY-MM-DD] [--window 14] [--stuck-days 3]
Columns: user_id, cohort, signup, resume, zones, bio, simulation, workshop_invited, workshop_completed, nps
The step columns hold the date the step was finished. Workshop columns: yes / no / blank. nps: 0-10 or blank.
Activated = the user reached a first simulation. Use IDs, not names, in this file.
"""
import argparse
from collections import defaultdict
from statistics import median
from common import as_of, load, pct, show_problems, table

STEPS = ["signup", "resume", "zones", "bio", "simulation"]
NAMES = {"signup": "Account set up", "resume": "Resume uploaded", "zones": "Expertise zones reviewed",
         "bio": "Bio page published", "simulation": "First simulation (activated)"}


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("file")
    p.add_argument("--as-of")
    p.add_argument("--window", type=int, default=14, help="days a user gets to activate")
    p.add_argument("--stuck-days", type=int, default=3)
    a = p.parse_args()
    today = as_of(a.as_of)
    raw, bad = load(a.file, ("user_id", "cohort", *STEPS, "workshop_invited", "workshop_completed", "nps"), STEPS, ("nps",))
    rows, ids = [], set()
    for r in raw:
        n = r["_row"]
        if not r["signup"] or not r["user_id"]:
            bad.append(f"Row {n}: skipped, needs user_id and signup date")
            continue
        if r["user_id"] in ids:
            bad.append(f"Row {n}: {r['user_id']} is a duplicate, skipped")
            continue
        ids.add(r["user_id"])
        for s in STEPS:
            if r[s] and r[s] > today:
                bad.append(f"Row {n}: {s} is after {today}")
            if r[s] and r[s] < r["signup"]:
                bad.append(f"Row {n}: {s} is before signup")
        if r["nps"] is not None and not 0 <= r["nps"] <= 10:
            bad.append(f"Row {n}: nps must be 0-10; ignored")
            r["nps"] = None
        rows.append(r)
    if not rows:
        raise SystemExit("No usable rows.")
    # A middle step with no date in any row is not recorded at all: show it as not
    # available instead of as a step nobody finished.
    have = [s for s in STEPS if s in ("signup", "simulation") or any(r[s] for r in rows)]
    for s in STEPS:
        if s not in have:
            bad.append(f"{NAMES[s]}: no dates in any row, so the step is shown as not available")
    total = len(rows)
    done = [r for r in rows if r["simulation"]]
    mature = [r for r in rows if (today - r["signup"]).days >= a.window]
    in_time = [r for r in mature if r["simulation"] and (r["simulation"] - r["signup"]).days <= a.window]
    print(f"# Activation report, {today}\n")
    print(f"**Activation rate: {pct(len(done), total)}**")
    print(f"- Activated within {a.window} days, counting only people who signed up at least {a.window} days ago: {pct(len(in_time), len(mature))}")
    days = [(r["simulation"] - r["signup"]).days for r in done if r["simulation"] >= r["signup"]]
    print(f"- Median time to activation: {f'{median(days):g} days' if days else 'not available'}")
    inv = [r for r in rows if r["workshop_invited"].lower() == "yes"]
    print(f"- Workshop completion: {pct(sum(r['workshop_completed'].lower() == 'yes' for r in inv), len(inv))}")
    sc = [r["nps"] for r in rows if r["nps"] is not None]
    if sc:
        v = 100 * (sum(s >= 9 for s in sc) - sum(s <= 6 for s in sc)) / len(sc)
        print(f"- Session NPS: {v:+.0f} from {len(sc)} response(s)" + (" (small sample, indicative only)" if len(sc) < 30 else ""))
    else:
        print("- Session NPS: not available")
    print("\n## Funnel\n")
    print(table(["Step", "Users", "Of signups"], [[NAMES[s], sum(bool(r[s]) for r in rows), pct(sum(bool(r[s]) for r in rows), total)]
                                                  if s in have else [NAMES[s], "not available", "not available"] for s in STEPS]))
    co = defaultdict(list)
    for r in rows:
        co[r["cohort"] or "none"].append(r)
    print("\n## By cohort\n")
    print(table(["Cohort", "Signups", "Activated"], [[c, len(x), pct(sum(bool(r["simulation"]) for r in x), len(x))] for c, x in sorted(co.items())]))
    print("\nInternal use. For an employer, report group totals only, and leave out any group under five.")
    stuck = []
    for r in rows:
        if r["simulation"]:
            continue
        last = max(r[s] for s in have if r[s])
        wait = (today - last).days
        if wait >= a.stuck_days:
            stuck.append((wait, r["user_id"], NAMES[next(s for s in have if not r[s])]))
    print(f"\n## Stuck {a.stuck_days}+ days\n")
    print(table(["User", "Days since last step", "Next step to help with"], [[u, w, s] for w, u, s in sorted(stuck, reverse=True)]) if stuck else "Nobody.")
    show_problems(bad)


if __name__ == "__main__":
    main()
