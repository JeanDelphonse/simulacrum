#!/usr/bin/env python3
"""Read an A/B test, or work out how many visitors one needs.

Result: python3 ab_test.py result --a 1200 60 --b 1180 84      (visitors conversions)
Plan:   python3 ab_test.py plan --baseline 0.05 --lift 0.20    (relative lift to detect)
Two-sided test at 5% significance; plan uses 80% power.
"""
import argparse
from math import ceil, sqrt
from statistics import NormalDist

Z = NormalDist()


def plan(base, lift):
    p1, p2 = base, base * (1 + lift)
    if not (0 < p1 < 1 and 0 < p2 < 1 and lift):
        raise SystemExit("Baseline and target must be between 0 and 1, and lift not zero.")
    za, zb, m = Z.inv_cdf(.975), Z.inv_cdf(.8), (p1 + p2) / 2
    n = (za * sqrt(2 * m * (1 - m)) + zb * sqrt(p1 * (1 - p1) + p2 * (1 - p2))) ** 2 / (p2 - p1) ** 2
    print(f"To detect {p1:.2%} to {p2:.2%}: {ceil(n):,} visitors per version. Fix this number before you start.")


def result(a, b):
    (na, ca), (nb, cb) = a, b
    if min(na, nb) <= 0 or min(ca, cb) < 0 or ca > na or cb > nb:
        raise SystemExit("Check the counts: conversions must be between 0 and visitors.")
    pa, pb, pool = ca / na, cb / nb, (ca + cb) / (na + nb)
    print(f"A: {pa:.2%} ({ca}/{na})\nB: {pb:.2%} ({cb}/{nb})")
    if min(ca, cb, na - ca, nb - cb) < 10:
        print("Verdict: too little data. Each version needs at least 10 conversions and 10 non-conversions.")
        return
    z = (pb - pa) / sqrt(pool * (1 - pool) * (1 / na + 1 / nb))
    pv = 2 * (1 - Z.cdf(abs(z)))
    se = sqrt(pa * (1 - pa) / na + pb * (1 - pb) / nb)
    lo, hi = pb - pa - 1.96 * se, pb - pa + 1.96 * se
    print(f"Difference B - A: {100 * (pb - pa):+.2f} points (95% interval {100 * lo:+.2f} to {100 * hi:+.2f}), p = {pv:.3f}")
    if pv < .05:
        print(f"Verdict: {'B' if pb > pa else 'A'} converts better, if the visitor count was fixed before the test began.")
    else:
        print("Verdict: no clear difference. This does not show that the versions are equal.")


p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
s = p.add_subparsers(dest="cmd", required=True)
r = s.add_parser("result")
r.add_argument("--a", nargs=2, type=int, required=True, metavar=("VISITORS", "CONVERSIONS"))
r.add_argument("--b", nargs=2, type=int, required=True, metavar=("VISITORS", "CONVERSIONS"))
q = s.add_parser("plan")
q.add_argument("--baseline", type=float, required=True)
q.add_argument("--lift", type=float, required=True)
x = p.parse_args()
result(x.a, x.b) if x.cmd == "result" else plan(x.baseline, x.lift)
