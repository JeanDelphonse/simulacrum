#!/usr/bin/env python3
"""Check the introduction register and work out which commissions are earned.

Usage: python3 introductions.py introductions.csv [--as-of YYYY-MM-DD] [--rates rates.csv] [--attribution-days N]
Columns: id, date, ambassador, client, contact, product, part_played, disclosed, status, close_date,
         payment_cleared, refund_end, net_revenue
product: transition-package, founder-track, venture, workshop
status: introduced, demo, qualified, won, lost      disclosed: yes / no
rates.csv: product, rate (0 to 1), from the signed ambassador agreement. Without it, no amount is shown.
Commission is earned after the payment clears AND the refund period ends.
"""
import argparse
from common import as_of, load, pct, show_problems, table

PRODUCTS = {"transition-package", "founder-track", "venture", "workshop"}
STATUS = ["introduced", "demo", "qualified", "won", "lost"]


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("file")
    p.add_argument("--as-of")
    p.add_argument("--rates")
    p.add_argument("--attribution-days", type=int, help="from the signed agreement")
    a = p.parse_args()
    today = as_of(a.as_of)
    dates = ("date", "close_date", "payment_cleared", "refund_end")
    rows, bad = load(a.file, ("id", "date", "ambassador", "client", "contact", "product", "part_played",
                              "disclosed", "status", *dates[1:], "net_revenue"), dates, ("net_revenue",))
    rates = {}
    if a.rates:
        rr, b2 = load(a.rates, ("product", "rate"), (), ("rate",))
        bad += [f"Rates file: {x}" for x in b2]
        for r in rr:
            if r["rate"] is not None and 0 < r["rate"] < 1:
                rates[r["product"].lower()] = r["rate"]
            else:
                bad.append(f"Rates file: {r['product']}: rate must be between 0 and 1")
    first, ids, ok = {}, set(), []
    for r in sorted(rows, key=lambda r: (r["date"] is None, r["date"] or today, r["_row"])):
        n, prod, st = r["_row"], r["product"].lower(), r["status"].lower()
        blank = [k for k in ("id", "date", "ambassador", "client", "contact", "part_played") if not r[k]]
        if blank:
            bad.append(f"Row {n}: incomplete, missing {', '.join(blank)}")
        if r["id"] and r["id"] in ids:
            bad.append(f"Row {n}: id {r['id']} is used twice")
        ids.add(r["id"])
        if prod == "simulation":
            bad.append(f"Row {n}: individual Simulations belong to the Partner Program; not eligible here")
            continue
        if prod not in PRODUCTS:
            bad.append(f"Row {n}: product '{r['product']}' is not eligible")
            continue
        if st not in STATUS:
            bad.append(f"Row {n}: unknown status '{r['status']}'")
            continue
        key = (r["client"].lower(), prod)
        if key in first:
            f = first[key]
            bad.append(f"Row {n}: {r['client']} / {prod} was already introduced on row {f['_row']} by {f['ambassador']}; "
                       "the Founder decides who is credited")
            r["_dup"] = True
        else:
            first[key] = r
        if r["disclosed"].lower() != "yes":
            bad.append(f"Row {n}: {r['client']}: commission disclosure not recorded")
        ok.append(r)
    counted = [r for r in ok if not r.get("_dup")]
    print(f"# Introduction register, {today}\n")
    print(table(["Status", "Introductions"], [[s, sum(r["status"].lower() == s for r in counted)] for s in STATUS]))
    won = [r for r in counted if r["status"].lower() == "won"]
    print(f"\n**Sales closed: {len(won)}.** Introduction to sale: {pct(len(won), len(counted))}")
    print("\n## Commission\n")
    out, total = [], 0.0
    for r in won:
        prod, state, amt = r["product"].lower(), "", ""
        if a.attribution_days is not None and r["date"] and r["close_date"] and (r["close_date"] - r["date"]).days > a.attribution_days:
            state = "Outside the attribution period"
        elif not r["payment_cleared"] or r["payment_cleared"] > today:
            state = "Waiting for payment to clear"
        elif not r["refund_end"]:
            state = "Refund end date missing"
        elif r["refund_end"] >= today:
            state = f"Refund period runs to {r['refund_end']}"
        elif r["net_revenue"] is None:
            state = "Net revenue missing"
        elif r["disclosed"].lower() != "yes":
            state = "On hold: disclosure not recorded"
        elif prod not in rates:
            state = "Earned; rate not supplied"
        else:
            x = round(r["net_revenue"] * rates[prod] + 1e-9, 2)
            total += x
            state, amt = "Earned", f"${x:,.2f}"
        out.append([r["id"], r["ambassador"], r["client"], prod, state, amt])
    print(table(["ID", "Ambassador", "Client", "Product", "State", "Amount"], out) if out else "No closed sales.")
    if rates:
        print(f"\nTotal earned: ${total:,.2f}. The Founder approves and pays; this script only calculates.")
    if a.attribution_days is None and won:
        print("\nThe attribution period was not checked. Pass --attribution-days from the signed agreement.")
    show_problems(bad)


if __name__ == "__main__":
    main()
