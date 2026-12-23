#!/usr/bin/env python3
"""Check whether a member's Layer 1 or Layer 2 plan adds up, before agents are configured.

Layer 1: python3 offer_math.py consulting --goal 6000 --rate 125 --hours-available 60 --hours-per-client 20 \\
             --reply-rate 0.08 --call-rate 0.5 --close-rate 0.25
Layer 2: python3 offer_math.py group --goal 3000 --price 300 --max-seats 12 --page-visit-to-signup 0.2 --signup-to-seat 0.1
Amounts are per month. Rates are 0 to 1. The member supplies every input; nothing here is a forecast.
"""
import argparse
from math import ceil

p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
s = p.add_subparsers(dest="cmd", required=True)
c = s.add_parser("consulting")
for n in ("goal", "rate", "hours-available", "hours-per-client", "reply-rate", "call-rate", "close-rate"):
    c.add_argument("--" + n, type=float, required=True)
g = s.add_parser("group")
for n in ("goal", "price", "max-seats", "page-visit-to-signup", "signup-to-seat"):
    g.add_argument("--" + n, type=float, required=True)
a = p.parse_args()
v = vars(a)
if any(x <= 0 for k, x in v.items() if k != "cmd"):
    p.error("every input must be above zero")
if any(v.get(k, 1) > 1 for k in ("reply_rate", "call_rate", "close_rate", "page_visit_to_signup", "signup_to_seat")):
    p.error("rates are fractions from 0 to 1, for example 0.08 for 8%")

if a.cmd == "consulting":
    hours = a.goal / a.rate
    clients = ceil(round(hours / a.hours_per_client, 9))
    msgs = ceil(round(clients / (a.reply_rate * a.call_rate * a.close_rate), 6))
    print(f"Billable hours needed: {hours:.1f} a month, of {a.hours_available:g} available")
    print(f"Clients needed: {clients}")
    print(f"Outreach needed to win them: {msgs} messages, {ceil(round(msgs * a.reply_rate, 6))} replies, "
          f"{ceil(round(msgs * a.reply_rate * a.call_rate, 6))} calls")
    if hours > a.hours_available:
        print(f"DOES NOT FIT: at {a.hours_available:g} hours the goal needs a rate of ${a.goal / a.hours_available:,.2f} an hour, "
              f"or the goal drops to ${a.hours_available * a.rate:,.2f}.")
    else:
        print("Fits the hours available.")
else:
    seats = ceil(round(a.goal / a.price, 9))
    signups = ceil(round(seats / a.signup_to_seat, 6))
    print(f"Seats needed: {seats} a month, room for {a.max_seats:g}")
    print(f"Waitlist signups needed: {signups}; page visits needed: {ceil(round(signups / a.page_visit_to_signup, 6))}")
    if seats > a.max_seats:
        print(f"DOES NOT FIT: a full group brings in ${a.max_seats * a.price:,.2f}. Add a group, change the price or lower the goal.")
    else:
        print("Fits the room available.")
print("These are the member's assumptions, not a forecast or a promise. Replace them with real results as they arrive.")
