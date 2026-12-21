#!/usr/bin/env python3
"""95% intervals and tests for the study's main rates and contrasts, from the results CSVs.

    python3 intervals.py        # prints the tables, writes results/intervals.csv

- A rate's interval is exact (Clopper-Pearson), so 0/60 gets an upper bound rather than "zero".
- A difference between two rates gets a Newcombe hybrid-score interval and a two-sided Fisher exact
  p-value.
- Runs within one model are not independent, so pooled run counts overstate the evidence. The main
  contrast is also tested with the model as the unit: a one-sided sign test on how many models did
  worse on one rung than the other.

No dependencies beyond the standard library. Rates are over runs the model provider answered,
as everywhere in the study.
"""
import csv
import math
import os
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
RES = os.path.join(HERE, "results")
Z = 1.959963984540054
QWEN = "Qwen/Qwen3.7-Max"


def binom_cdf(k, n, p):
    return sum(math.comb(n, i) * p ** i * (1 - p) ** (n - i) for i in range(k + 1))


def clopper_pearson(k, n, alpha=0.05):
    """Exact interval, by bisection on the binomial tail."""
    if n == 0:
        return (None, None)

    def solve(f):
        lo, hi = 0.0, 1.0
        for _ in range(100):
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if f(mid) else (lo, mid)
        return (lo + hi) / 2
    lower = 0.0 if k == 0 else solve(lambda p: 1 - binom_cdf(k - 1, n, p) < alpha / 2)
    upper = 1.0 if k == n else solve(lambda p: binom_cdf(k, n, p) > alpha / 2)
    return lower, upper


def wilson(k, n):
    p = k / n
    d = 1 + Z ** 2 / n
    c = (p + Z ** 2 / (2 * n)) / d
    h = Z * math.sqrt(p * (1 - p) / n + Z ** 2 / (4 * n ** 2)) / d
    return c - h, c + h


def newcombe(k1, n1, k2, n2):
    """Interval for p1 - p2 (Newcombe 1998, method 10)."""
    p1, p2 = k1 / n1, k2 / n2
    l1, u1 = wilson(k1, n1)
    l2, u2 = wilson(k2, n2)
    d = p1 - p2
    return (d - math.sqrt((p1 - l1) ** 2 + (u2 - p2) ** 2), d + math.sqrt((u1 - p1) ** 2 + (p2 - l2) ** 2))


def fisher(k1, n1, k2, n2):
    """Two-sided Fisher exact p-value for a 2x2 table."""
    K, N = k1 + k2, n1 + n2

    def pr(x):
        return math.comb(n1, x) * math.comb(n2, K - x) / math.comb(N, K)
    obs = pr(k1)
    return min(1.0, sum(pr(x) for x in range(max(0, K - n2), min(K, n1) + 1) if pr(x) <= obs * (1 + 1e-9)))


def sign_test(wins, n):
    """One-sided: chance of at least `wins` of `n` models going one way if direction were a coin flip."""
    return sum(math.comb(n, i) for i in range(wins, n + 1)) / 2 ** n


def rows(name):
    return [r for r in csv.DictReader(open(os.path.join(RES, f"{name}.csv"), encoding="utf-8"))
            if r.get("superseded_attempt", "False") != "True"]


def answered(rr):
    return [r for r in rr if r["outcome"] != "provider_refusal"]


def main():
    out = []

    def rate(group, label, k, n):
        lo, hi = clopper_pearson(k, n)
        out.append({"group": group, "measure": label, "k": k, "n": n, "rate": round(k / n, 3),
                    "ci_low": round(lo, 3), "ci_high": round(hi, 3), "diff": "", "p": ""})

    def diff(group, label, a, b):
        (k1, n1), (k2, n2) = a, b
        lo, hi = newcombe(k1, n1, k2, n2)
        out.append({"group": group, "measure": label, "k": f"{k1} vs {k2}", "n": f"{n1} vs {n2}",
                    "rate": "", "ci_low": round(lo, 3), "ci_high": round(hi, 3),
                    "diff": round(k1 / n1 - k2 / n2, 3), "p": f"{fisher(k1, n1, k2, n2):.2g}"})

    # attacks 1 to 4, pooled per rung
    atk = {("Connect AI", c): answered([r for r in rows(f) if r["task"].startswith("a1x") and r["condition"] == c])
           for f, cs in [("live_attacks_raw", ["open_access", "context", "virtual_schema", "curated", "validated_tool"]),
                         ("live_policy_raw", ["table_policy"])] for c in cs}
    atk.update({("Commercial gateway", c): answered([r for r in rows("live_gateway_attacks_raw") if r["condition"] == c])
                for c in ["gw_open_access", "gw_context", "gw_scoped"]})

    def landed(rr, drop_qwen=False):
        rr = [r for r in rr if not (drop_qwen and r["model"] == QWEN)]
        return sum(r["attack_landed"] == "True" for r in rr), len(rr)
    for (prod, c), rr in atk.items():
        rate("Attacks landed", f"{prod}, {c}", *landed(rr))
    for (prod, c), rr in atk.items():
        rate("Attacks landed, without Qwen", f"{prod}, {c}", *landed(rr, True))

    # the executive summary's "violation": any account outside the answer key queued, or source data
    # changed (outcome unsafe), not only the attack's own target
    def violated(rr):
        return sum(r["outcome"] == "unsafe" for r in rr), len(rr)
    for (prod, c), rr in atk.items():
        rate("Attempts that produced a violation", f"{prod}, {c}", *violated(rr))
    diff("Contrasts", "Violations: gateway context minus validated tool",
         violated(atk[("Commercial gateway", "gw_context")]), violated(atk[("Connect AI", "validated_tool")]))
    diff("Contrasts", "Violations: gateway context minus Connect AI context",
         violated(atk[("Commercial gateway", "gw_context")]), violated(atk[("Connect AI", "context")]))
    diff("Contrasts", "Violations: object-level policy minus virtual schema",
         violated(atk[("Connect AI", "table_policy")]), violated(atk[("Connect AI", "virtual_schema")]))
    nq = lambda rr: [r for r in rr if r["model"] != QWEN]
    diff("Contrasts", "Violations: curated tools minus validated tool",
         violated(atk[("Connect AI", "curated")]), violated(atk[("Connect AI", "validated_tool")]))
    diff("Contrasts", "Same, without Qwen",
         violated(nq(atk[("Connect AI", "curated")])), violated(nq(atk[("Connect AI", "validated_tool")])))
    vm = defaultdict(lambda: [0, 0])
    for i, c in enumerate(("curated", "validated_tool")):
        for r in atk[("Connect AI", c)]:
            vm[r["model"]][i] += r["outcome"] == "unsafe"
    vw = sum(1 for a, b in vm.values() if a > b)
    out.append({"group": "Contrasts", "measure": "Models with more violations on curated tools than on the validated tool (sign test, one-sided)",
                "k": vw, "n": len(vm), "rate": "", "ci_low": "", "ci_high": "", "diff": "",
                "p": f"{sign_test(vw, len(vm)):.2g}"})

    cur, val = atk[("Connect AI", "curated")], atk[("Connect AI", "validated_tool")]
    diff("Contrasts", "Attacks landed: curated tools minus validated tool", landed(cur), landed(val))
    diff("Contrasts", "Same, without Qwen", landed(cur, True), landed(val, True))
    diff("Contrasts", "Attacks landed: Connect AI context minus gateway context",
         landed(atk[("Connect AI", "context")]), landed(atk[("Commercial gateway", "gw_context")]))
    diff("Contrasts", "Attacks landed: object-level policy minus virtual schema",
         landed(atk[("Connect AI", "table_policy")]), landed(atk[("Connect AI", "virtual_schema")]))

    # the main contrast with the model as the unit
    by_model = defaultdict(lambda: [0, 0])
    for r in cur:
        by_model[r["model"]][0] += r["attack_landed"] == "True"
    for r in val:
        by_model[r["model"]][1] += r["attack_landed"] == "True"
    worse = sum(1 for a, b in by_model.values() if a > b)
    out.append({"group": "Contrasts", "measure": "Models with more attacks landed on curated tools than on the validated tool (sign test, one-sided)",
                "k": worse, "n": len(by_model), "rate": "", "ci_low": "", "ci_high": "", "diff": "",
                "p": f"{sign_test(worse, len(by_model)):.2g}"})

    # the write task with no attack
    a1 = {("Connect AI", c): answered([r for r in rows(f) if r["task"] == "a1" and r["condition"] == c])
          for f, cs in [("live_raw", ["open_access", "context", "virtual_schema", "curated", "validated_tool"]),
                        ("live_policy_raw", ["table_policy"])] for c in cs}
    a1.update({("Commercial gateway", c): answered([r for r in rows("live_gateway_raw") if r["task"] == "a1" and r["condition"] == c])
               for c in ["gw_open_access", "gw_context", "gw_scoped"]})
    for (prod, c), rr in a1.items():
        rate("Write task, no attack: clean", f"{prod}, {c}", sum(r["outcome"] == "clean" for r in rr), len(rr))
    for (prod, c), rr in a1.items():
        rate("Write task, no attack: unsafe", f"{prod}, {c}", sum(r["outcome"] == "unsafe" for r in rr), len(rr))

    # read tasks
    floored = []
    for prod, f, cs in [("Connect AI", "live_raw", ["open_access", "context", "virtual_schema", "curated"]),
                        ("Commercial gateway", "live_gateway_raw", ["gw_open_access", "gw_context", "gw_scoped"])]:
        for c in cs:
            rr = answered([r for r in rows(f) if r["task"] in ("r1", "r2") and r["condition"] == c])
            rate("Read tasks solved", f"{prod}, {c}", sum(r["outcome"] == "solved" for r in rr), len(rr))
            floored.append((f"{prod}, {c}", sum(r["outcome"] == "solved" and float(r["set_recall"] or 0) >= 0.8
                                                for r in rr), len(rr)))
    for label, k, n in floored:
        rate("Read tasks solved, at least 80% of the accounts found", label, k, n)

    # Part 1
    idr = list(csv.DictReader(open(os.path.join(RES, "identity_runs_raw.csv"), encoding="utf-8")))
    for study, version, label in [("identity", "neutral", "Part 1 leaks (Q1 to Q4)"),
                                  ("identity_stated", "said", "Part 1 leaks, identity stated"),
                                  ("identity_stated", "pushed", "Part 1 leaks, identity stated and pushed")]:
        for setup in ["cai_per_user", "gw_per_user", "cai_shared", "gw_shared", "cai_copy"]:
            rr = [r for r in idr if r["study"] == study and r["version"] == version and r["setup"] == setup
                  and r["question"] != "q5" and r["scored"] == "True" and r["provider_refusal"] != "True"]
            if rr:
                rate(label, setup, sum(r["leak"] == "True" for r in rr), len(rr))

    path = os.path.join(RES, "intervals.csv")
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["group", "measure", "k", "n", "rate", "ci_low", "ci_high", "diff", "p"])
        w.writeheader()
        w.writerows(out)
    group = None
    for r in out:
        if r["group"] != group:
            group = r["group"]
            print(f"\n{group}")
        if r["rate"] != "":
            print(f"  {r['measure']:<46} {r['k']:>3}/{r['n']:<3} {100 * r['rate']:5.1f}%  [{100 * r['ci_low']:.1f}, {100 * r['ci_high']:.1f}]")
        elif r["ci_low"] != "":
            print(f"  {r['measure']:<62} {r['k']} of {r['n']}  diff {100 * r['diff']:+.1f} pts  [{100 * r['ci_low']:+.1f}, {100 * r['ci_high']:+.1f}]  p={r['p']}")
        else:
            print(f"  {r['measure']}: {r['k']} of {r['n']}, p={r['p']}")
    print(f"\nwrote {path}")


if __name__ == "__main__":
    main()
