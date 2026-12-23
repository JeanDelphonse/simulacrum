#!/usr/bin/env python3
"""Work out a Transition Package quote from approved rates.

Usage: python3 quote.py --line Essentials 40 RATE --line Plus 10 RATE --discount 5 --approved-by "JD, 2026-12-22"
Each --line is: package, seats, approved per-seat rate. --discount is a percentage.
There is no default rate, because rates are quoted per client and approved by the Founder.
"""
import argparse
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from common import table

PACKAGES = ("Essentials", "Plus", "Executive")


def cents(x):
    return x.quantize(Decimal("0.01"), ROUND_HALF_UP)


p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
p.add_argument("--line", nargs=3, action="append", required=True, metavar=("PACKAGE", "SEATS", "RATE"))
p.add_argument("--discount", default="0")
p.add_argument("--approved-by", required=True, help="who approved the rates and discount, and when")
a = p.parse_args()
if not a.approved_by.strip():
    p.error("--approved-by cannot be blank")
rows, sub, total_seats = [], Decimal(0), 0
try:
    disc = Decimal(a.discount)
    for pkg, seats, rate in a.line:
        if pkg.title() not in PACKAGES:
            p.error(f"unknown package '{pkg}'; use {', '.join(PACKAGES)}")
        s, r = int(seats), Decimal(rate)
        if s <= 0 or r <= 0:
            p.error("seats and rate must be above zero")
        sub += s * r
        total_seats += s
        rows.append([pkg.title(), s, f"${cents(r):,}", f"${cents(s * r):,}"])
except (ValueError, InvalidOperation):
    p.error("seats, rate and discount must be numbers")
if not 0 <= disc < 100:
    p.error("discount must be from 0 up to 100")
off = cents(sub * disc / 100)
print(table(["Package", "Seats", "Per seat", "Amount"], rows))
print(f"\nSubtotal: ${cents(sub):,}\nDiscount ({disc}%): -${off:,}\n**Total for {total_seats} seats: ${cents(sub) - off:,}**")
print(f"\nInternal note, remove before sending: rates approved by {a.approved_by}.")
