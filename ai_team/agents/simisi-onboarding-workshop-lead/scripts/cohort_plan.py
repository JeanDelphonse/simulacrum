#!/usr/bin/env python3
"""How many cohorts, sessions and hours it takes to onboard a number of people.

Usage: python3 cohort_plan.py --people 1000 --cohort-size 25 --sessions 2 --hours 1.5 --prep-hours 1 --weeks 12 --facilitators 1
Every input is an assumption you choose. State them when you report the result.
"""
import argparse
from math import ceil

p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
for n, t in (("people", int), ("cohort-size", int), ("sessions", int), ("hours", float), ("weeks", int), ("facilitators", int)):
    p.add_argument("--" + n, type=t, required=True)
p.add_argument("--prep-hours", type=float, default=0, help="preparation and follow-up per session")
a = p.parse_args()
if min(a.people, a.cohort_size, a.sessions, a.hours, a.weeks, a.facilitators) <= 0 or a.prep_hours < 0:
    p.error("all inputs must be above zero (prep-hours may be 0)")
cohorts = ceil(a.people / a.cohort_size)
sessions = cohorts * a.sessions
hours = sessions * (a.hours + a.prep_hours)
print(f"Cohorts: {cohorts} (up to {a.cohort_size} people each)")
print(f"Sessions: {sessions} in total, about {sessions / a.weeks:.1f} a week")
print(f"Facilitator time: {hours:g} hours in total, about {hours / a.weeks / a.facilitators:.1f} hours a week each")
