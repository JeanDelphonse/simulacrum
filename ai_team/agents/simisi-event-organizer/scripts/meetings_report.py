#!/usr/bin/env python3
"""Meetings held, time to first meeting, no-shows, and follow-ups that are due.

Usage: python3 meetings_report.py meetings.csv [--as-of YYYY-MM-DD] [--week-start YYYY-MM-DD] [--wait-days 3]
Columns: person_id, type, joined, teammate, meeting_date, status, outcome, next_step, next_owner, next_due, next_done
type: member, founder, partner, transition
status: to-schedule, invited, booked, held, no-show, cancelled        next_done: yes / no
"""
import argparse
from datetime import timedelta
from statistics import median
from common import as_of, load, pct, show_problems, table

TYPES = ["member", "founder", "partner", "transition"]
STATUS = {"to-schedule", "invited", "booked", "held", "no-show", "cancelled"}


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("file")
    p.add_argument("--as-of")
    p.add_argument("--week-start")
    p.add_argument("--wait-days", type=int, default=3)
    a = p.parse_args()
    today = as_of(a.as_of)
    ws = as_of(a.week_start) if a.week_start else today - timedelta(days=today.weekday())
    dates = ("joined", "meeting_date", "next_due")
    raw, bad = load(a.file, ("person_id", "type", *dates, "teammate", "status", "outcome", "next_step", "next_owner", "next_done"), dates)
    rows, act = [], []
    for r in raw:
        r["type"], r["status"] = r["type"].lower(), r["status"].lower()
        if r["type"] not in TYPES or r["status"] not in STATUS or not r["person_id"]:
            bad.append(f"Row {r['_row']}: skipped, needs person_id and a known type and status")
            continue
        rows.append(r)
    booked = {}
    met = {r["person_id"] for r in rows if r["status"] == "held"}
    ahead = {r["person_id"] for r in rows if r["status"] == "booked"}
    for r in rows:
        n, who, st = r["_row"], r["person_id"], r["status"]
        if st in ("held", "booked", "no-show") and not r["meeting_date"]:
            bad.append(f"Row {n}: {who}: {st} but no meeting date")
        if st == "held" and r["meeting_date"] and r["meeting_date"] > today:
            bad.append(f"Row {n}: {who}: marked held on a future date")
        if st in ("to-schedule", "invited"):
            wait = (today - r["joined"]).days if r["joined"] else None
            if wait is None:
                bad.append(f"Row {n}: {who}: no joined date")
            elif wait >= a.wait_days:
                act.append([who, r["type"], f"waiting {wait} days for a first meeting", r["teammate"] or "assign someone"])
        elif st == "booked":
            if not r["teammate"]:
                act.append([who, r["type"], "booked with no teammate", "assign someone"])
            if r["meeting_date"] and r["meeting_date"] < today:
                act.append([who, r["type"], f"meeting on {r['meeting_date']} has no outcome", r["teammate"]])
        elif st == "no-show" and who not in met and who not in ahead:
            act.append([who, r["type"], "missed the meeting: offer a new time", r["teammate"]])
        elif st == "held":
            if not r["outcome"]:
                act.append([who, r["type"], "outcome not recorded", r["teammate"]])
            if r["next_step"] and r["next_done"].lower() != "yes":
                if not r["next_owner"] or not r["next_due"]:
                    act.append([who, r["type"], f"next step has no owner or date: {r['next_step']}", r["next_owner"] or "assign someone"])
                elif r["next_due"] < today:
                    act.append([who, r["type"], f"overdue since {r['next_due']}: {r['next_step']}", r["next_owner"]])
    held = [r for r in rows if r["status"] == "held"]
    week = [r for r in held if r["meeting_date"] and ws <= r["meeting_date"] < ws + timedelta(days=7)]
    missed = sum(r["status"] == "no-show" for r in rows)
    for r in held:
        if r["meeting_date"] and r["joined"]:
            if r["meeting_date"] < r["joined"]:
                bad.append(f"Row {r['_row']}: {r['person_id']}: met before joining")
            else:
                d = (r["meeting_date"] - r["joined"]).days
                booked[r["person_id"]] = min(d, booked.get(r["person_id"], d))
    steps = [r for r in held if r["next_step"]]
    print(f"# One-to-one meetings, week of {ws}\n")
    print(f"**Held this week: {len(week)}.** Held in total: {len(held)}.\n")
    print(table(["Type", "Held this week", "Held in total", "Booked ahead", "Waiting"],
                [[t, sum(r["type"] == t for r in week), sum(r["type"] == t for r in held),
                  sum(r["type"] == t and r["status"] == "booked" and bool(r["meeting_date"]) and r["meeting_date"] >= today for r in rows),
                  sum(r["type"] == t and r["status"] in ("to-schedule", "invited") for r in rows)] for t in TYPES]))
    print(f"\n- Median days from joining to first meeting: {f'{median(booked.values()):g}' if booked else 'not available'}")
    print(f"- No-show rate: {pct(missed, missed + len(held))}")
    print(f"- Follow-ups completed: {pct(sum(r['next_done'].lower() == 'yes' for r in steps), len(steps))}")
    print("\n## Needs action\n")
    print(table(["Person", "Type", "What", "Who"], act) if act else "Nothing waiting.")
    show_problems(bad)


if __name__ == "__main__":
    main()
