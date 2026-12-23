#!/usr/bin/env python3
"""Pipeline summary, overdue actions and late quotes.

Usage: python3 pipeline_report.py deals.csv [--as-of YYYY-MM-DD] [--stale-days 14]
Columns: account, segment, stage, seats, rate, rate_source, probability, inquiry_date,
         quote_sent, last_contact, next_step, next_date, owner
Stages: lead, qualified, proposal, negotiation, won, lost
rate and probability may be blank. A blank stays "not priced"; it is never guessed.
"""
import argparse
from common import as_of, business_days_after, load, show_problems, table

STAGES = ["lead", "qualified", "proposal", "negotiation", "won", "lost"]


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("file")
    p.add_argument("--as-of")
    p.add_argument("--stale-days", type=int, default=14)
    a = p.parse_args()
    today = as_of(a.as_of)
    dates = ("inquiry_date", "quote_sent", "last_contact", "next_date")
    rows, bad = load(a.file, ("account", "segment", "stage", "seats", "rate", "rate_source", "probability",
                              *dates, "next_step", "owner"), dates, ("seats", "rate", "probability"))
    agg = {s: [0, 0, 0.0, 0] for s in STAGES}
    act, weighted, unweighted, names = [], 0.0, 0, {}
    for r in rows:
        n, name, st = r["_row"], r["account"], r["stage"].lower()
        if st not in agg:
            bad.append(f"Row {n}: {name}: unknown stage '{r['stage']}', skipped")
            continue
        if name.lower() in names:
            bad.append(f"Row {n}: {name} also appears on row {names[name.lower()]}; check it is a separate deal")
        names.setdefault(name.lower(), n)
        x = agg[st]
        x[0] += 1
        x[1] += r["seats"] or 0
        value = r["seats"] * r["rate"] if r["seats"] is not None and r["rate"] is not None else None
        if value is None:
            x[3] += 1
        else:
            x[2] += value
            if not r["rate_source"]:
                bad.append(f"Row {n}: {name}: rate has no rate_source (who approved it, and when)")
        pr = r["probability"]
        if pr is not None and not 0 <= pr <= 1:
            bad.append(f"Row {n}: {name}: probability must be between 0 and 1; ignored")
            pr = None
        if st in ("won", "lost"):
            continue
        if value is not None and pr is not None:
            weighted += value * pr
        else:
            unweighted += 1
        why = []
        if r["inquiry_date"]:
            due = business_days_after(r["inquiry_date"], 1)
            if not r["quote_sent"] and today > due and st in ("lead", "qualified", "proposal"):
                why.append(f"quote was due {due} (one business day)")
        if not r["next_step"] or not r["next_date"]:
            why.append("no dated next step")
        elif r["next_date"] < today:
            why.append(f"next step overdue since {r['next_date']}")
        if not r["last_contact"]:
            why.append("no contact recorded")
        elif (today - r["last_contact"]).days > a.stale_days:
            why.append(f"no contact for {(today - r['last_contact']).days} days")
        if not r["owner"]:
            why.append("no owner")
        if why:
            act.append([name, st, "; ".join(why), r["next_step"] or "set one", r["owner"] or "none"])
    print(f"# Pipeline, {today}\n")
    print(table(["Stage", "Deals", "Seats", "Priced value", "Deals not priced"],
                [[s, x[0], f"{x[1]:g}", f"${x[2]:,.2f}", x[3]] for s, x in agg.items()]))
    print(f"\nOpen value weighted by the probabilities in the file: **${weighted:,.2f}**. "
          f"{unweighted} open deal(s) left out because the rate, seats or probability is blank.")
    print("\n## Needs action\n")
    print(table(["Account", "Stage", "Why", "Next step", "Owner"], act) if act else "Nothing overdue.")
    show_problems(bad)


if __name__ == "__main__":
    main()
