#!/usr/bin/env python3
"""Free-to-paid conversion, simulations per payer, repeat rate, and who to coach next.

Usage: python3 conversion_report.py customers.csv [--as-of YYYY-MM-DD] [--target 0.35]
Columns: user_id, signup, activated, first_paid, paid_simulations, zones_simulated,
         coaching_sessions, first_result, last_contact
Dates are YYYY-MM-DD or blank. first_result = date of the first visible result from an agent.
Conversion is payers divided by all free signups in the file. The 35% default target is on the careers page.
"""
import argparse
from statistics import median
from common import as_of, load, pct, show_problems, table


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("file")
    p.add_argument("--as-of")
    p.add_argument("--target", type=float, default=.35)
    a = p.parse_args()
    today = as_of(a.as_of)
    dates = ("signup", "activated", "first_paid", "first_result", "last_contact")
    nums = ("paid_simulations", "zones_simulated", "coaching_sessions")
    raw, bad = load(a.file, ("user_id", *dates, *nums), dates, nums)
    rows, ids = [], set()
    for r in raw:
        n = r["_row"]
        if not r["user_id"] or r["user_id"] in ids or not r["signup"]:
            bad.append(f"Row {n}: skipped, blank or duplicate user_id, or no signup date")
            continue
        ids.add(r["user_id"])
        if bool(r["first_paid"]) != bool(r["paid_simulations"]):
            bad.append(f"Row {n}: {r['user_id']}: first_paid and paid_simulations disagree; counted by first_paid")
        for d in dates:
            if r[d] and (r[d] > today or r[d] < r["signup"]):
                bad.append(f"Row {n}: {r['user_id']}: {d} is before signup or in the future")
        rows.append(r)
    if not rows:
        raise SystemExit("No usable rows.")
    pay = [r for r in rows if r["first_paid"]]
    act = [r for r in rows if r["activated"]]
    sims = sum(r["paid_simulations"] or 0 for r in pay)
    rep = sum((r["paid_simulations"] or 0) >= 2 for r in pay)
    ttr = [(r["first_result"] - r["signup"]).days for r in rows if r["first_result"] and r["first_result"] >= r["signup"]]
    need = max(0, -(-round(a.target * len(rows) * 1e6) // 10**6) - len(pay))
    print(f"# Conversion report, {today}\n")
    print(f"**Free to paid: {pct(len(pay), len(rows))}**, target {a.target:.0%}. "
          + (f"{need} more payer(s) needed at today's signup count." if need else "Target met."))
    print(f"- Paid, among activated users only: {pct(sum(bool(r['first_paid']) for r in act), len(act))}")
    print(f"- Simulations per payer: {f'{sims / len(pay):.2f}' if pay else 'not available'} (target 1 to 2)")
    print(f"- Bought a second simulation: {pct(rep, len(pay))}")
    print(f"- Median time to first result: {f'{median(ttr):g} days' if ttr else 'not available'}")
    print(f"- Coaching sessions held: {sum(r['coaching_sessions'] or 0 for r in rows):g}")
    if len(rows) < 30:
        print("\nFewer than 30 users, so one person moves these rates a lot.")
    # With no first_result in any row, results are not recorded: payers can't be
    # sorted by result, so they are left out of the list rather than all marked "no result".
    no_result = all(r["first_result"] is None for r in rows)
    if no_result:
        bad.append("first_result is not recorded for anyone, so paid users are not ranked by result")
    todo = []
    for r in rows:
        if r["activated"] and not r["first_paid"]:
            why = "Activated, not paid: review the result together"
        elif no_result:
            continue
        elif r["first_paid"] and not r["first_result"]:
            why = "Paid, no result yet: set up the first Layer 1 agent"
        elif r["first_paid"] and r["first_result"] and (r["zones_simulated"] or 0) < 2:
            why = "Has a result: discuss a second expertise zone"
        else:
            continue
        wait = (today - r["last_contact"]).days if r["last_contact"] else None
        rank = 0 if why.startswith("Paid") else 1 if why.startswith("Act") else 2
        todo.append((rank, -(wait if wait is not None else 10**6), r["user_id"], why, "never" if wait is None else f"{wait} days ago"))
    print("\n## Coach next\n")
    print(table(["User", "Why", "Last contact"], [t[2:] for t in sorted(todo)]) if todo else "Nobody waiting.")
    show_problems(bad)


if __name__ == "__main__":
    main()
