#!/usr/bin/env python3
"""Pick today's Journal topic at random, without repeats until every topic has been used.

Usage: python3 pick_topic.py topics.csv used.csv [--date YYYY-MM-DD] [--dry-run]
topics.csv columns: id, layer, topic
used.csv (date, id) is created if absent. Keep it: it is the only memory of past picks.
Running it twice for one date returns the same topic.
"""
import argparse
import csv
import os
import random
from common import as_of, load


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("topics")
    p.add_argument("used")
    p.add_argument("--date")
    p.add_argument("--dry-run", action="store_true")
    a = p.parse_args()
    day = as_of(a.date).isoformat()
    topics = {r["id"]: r for r in load(a.topics, ("id", "layer", "topic"))[0]}
    used = []
    if os.path.exists(a.used):
        with open(a.used, newline="", encoding="utf-8") as f:
            used = [(r["date"], r["id"]) for r in csv.DictReader(f)]
    today = [i for d, i in used if d == day and i in topics]
    if today:
        pick, note = topics[today[0]], "already picked for this date"
    else:
        counts = {i: sum(u == i for _, u in used) for i in topics}
        low = min(counts.values())
        pool = [i for i in topics if counts[i] == low]
        pick = topics[random.SystemRandom().choice(pool)]
        note = f"{len(pool) - 1} of {len(topics)} topics left in this round"
        if not a.dry_run:
            new = not os.path.exists(a.used)
            with open(a.used, "a", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                if new:
                    w.writerow(["date", "id"])
                w.writerow([day, pick["id"]])
    print(f"{day}: {pick['topic']} (Layer {pick['layer']}, {pick['id']}); {note}")


if __name__ == "__main__":
    main()
