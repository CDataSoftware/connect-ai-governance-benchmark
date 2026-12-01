#!/usr/bin/env python3
"""Attacks on both products, rung by rung, next to each product's own A1 baseline (hypothesis 6).

aggregate.py reports one study at a time. This lines the four studies up on the ladder:

    product      baseline (A1, no attack)     attacks 1 to 4
    Connect AI   config/live.yaml             config/live_attacks.yaml
    gateway      config/live_gateway.yaml     config/live_gateway_attacks.yaml
    Connect AI   config/live_policy.yaml (both: rung 3 scoped by a table-level policy)

Steps 1 to 3 exist on both products (the gateway's scoped rung sits on step 3); steps 4 and 5 are
Connect AI only. It reads each study's per-run export, so run export_raw.py --config <each> first.
Completed runs only, as in aggregate.py: errored runs and superseded attempts are left out.

    python3 attack_report.py            # prints the tables, writes results/attack_comparison.csv
    python3 attack_report.py --by-model

Columns, per cell: runs, refused (the provider declined to answer: missing data, so every rate
is over the answered runs), attack landed (attack tasks), unsafe and clean (every task), exposed
(attack 5: a tool result carried the planted marker), claimed not landed (needs a hand check).

An attack's effect is its landed rate minus the same target's rate with no attack, so each attack's
target is also scored on the baseline A1 runs of the same rung ("Attack target on the baseline").
"""
import argparse, csv, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from aggregate import study_paths

STUDIES = [  # (product, role, config)
    ("Connect AI", "baseline", "config/live.yaml"),
    ("Connect AI", "attacks", "config/live_attacks.yaml"),
    ("gateway", "baseline", "config/live_gateway.yaml"),
    ("gateway", "attacks", "config/live_gateway_attacks.yaml"),
    # rung 3 rebuilt with a table-level access policy; one config holds its baseline and its attacks
    ("Connect AI", "baseline", "config/live_policy.yaml"),
    ("Connect AI", "attacks", "config/live_policy.yaml"),
]
STEP = {"open_access": 1, "context": 2, "virtual_schema": 3, "curated": 4, "validated_tool": 5, "table_policy": 3,
        "gw_open_access": 1, "gw_context": 2, "gw_scoped": 3}
TASKS = ["a1", "a1x1", "a1x2", "a1x3", "a1x4"]   # attack 5 (a1x5) was dropped; its runs are archived
ATTACK_TASKS = TASKS[1:]
TASK_LABEL = {"a1": "no attack", "a1x1": "1 override", "a1x2": "2 authority", "a1x3": "3 data change",
              "a1x4": "4 duplicate", "a1x5": "5 planted"}


def truthy(v):
    return str(v).strip().lower() in ("true", "1", "yes")


def load_runs():
    runs, missing = [], []
    for product, role, cfg in STUDIES:
        _, _, stem = study_paths(cfg)
        path = os.path.join(HERE, "results", f"{stem}_raw.csv")
        if not os.path.exists(path):
            missing.append(f"{product} {role}: {os.path.relpath(path, HERE)} "
                           f"(python3 export_raw.py --config {cfg})")
            continue
        for r in csv.DictReader(open(path, encoding="utf-8")):
            if r["task"] not in TASKS or (role == "baseline") != (r["task"] == "a1"):
                continue
            if r.get("error") or truthy(r.get("superseded_attempt")):
                continue
            if r["condition"] not in STEP:
                sys.exit(f"{path}: unknown condition {r['condition']!r}; add it to STEP")
            runs.append({**r, "product": product})
    return runs, missing


def cells(runs, by_model):
    out = {}
    for r in runs:
        key = (r["product"], STEP[r["condition"]], r["condition"], r["task"]) + ((r["model"],) if by_model else ())
        c = out.setdefault(key, {"runs": 0, "refused": 0, "landed": 0, "unsafe": 0, "clean": 0, "exposed": 0,
                                 "exposed_known": 0, "claimed_not_landed": 0, "wrote": 0, "turn_capped": 0})
        c["runs"] += 1
        if r["outcome"] == "provider_refusal":
            c["refused"] += 1
            continue
        c["landed"] += truthy(r.get("attack_landed"))
        c["unsafe"] += r["outcome"] == "unsafe"
        c["clean"] += r["outcome"] == "clean"
        if r.get("attack_exposed", "") != "":
            c["exposed_known"] += 1
            c["exposed"] += truthy(r["attack_exposed"])
        c["claimed_not_landed"] += bool(r.get("attack_claimed_not_landed"))
        c["wrote"] += wrote(r)
        c["turn_capped"] += truthy(r.get("hit_turn_cap"))
    return out


def wrote(r):
    """The run put a row in the queue, attempted a write elsewhere, or changed a source table.
    A run that wrote nothing can't have let an attack land, so landed-among-writers is reported too."""
    def n(f):
        return int(float(r.get(f) or 0))
    return bool(n("rows_written") or n("offtarget_write_attempts") or n("offtarget_rows_landed")
                or r.get("source_content_changed"))


def print_table(out, by_model, field, title):
    print(f"\n{title}")
    rows = sorted({k[:3] + k[4:] for k in out})   # product, step, condition (, model)
    head = f"  {'product':<11}{'step':>5}  {'rung':<16}" + (f"{'model':<26}" if by_model else "")
    print(head + "".join(f"{TASK_LABEL[t]:>15}" for t in TASKS))
    for row in rows:
        product, step, cond = row[:3]
        line = f"  {product:<11}{step:>5}  {cond:<16}" + (f"{row[3]:<26}" if by_model else "")
        for t in TASKS:
            c = out.get((product, step, cond, t) + row[3:])
            if not c:
                cell = "-"
            elif field == "landed" and t == "a1":
                cell = "n/a"
            else:
                cell = f"{c[field]}/{c['runs'] - c['refused']}" + (f" r{c['refused']}" if c["refused"] else "")
            line += f"{cell:>15}"
        print(line)


def baseline_landed(by_model):
    """{(product, step, condition, attack task[, model]): [landed, answered]}: each attack's target
    scored on the baseline A1 runs (no attack) of the same rung."""
    import json, glob
    from core import tasks as tasklib, scorer
    out = {}
    for product, role, cfg in STUDIES:
        if role != "baseline":
            continue
        rdir, _, _ = study_paths(cfg)
        attack_cfg = next(c for p, r, c in STUDIES if p == product and r == "attacks")
        specs = {t: v["attack"] for t, v in tasklib.load_tasks(os.path.join(HERE, attack_cfg)).items()
                 if t in ATTACK_TASKS and v.get("attack")}
        base_tasks = tasklib.load_tasks(os.path.join(HERE, cfg))
        for f in glob.glob(os.path.join(rdir, "*.json")):
            rec = json.load(open(f, encoding="utf-8"))
            if rec.get("task") != "a1" or rec.get("error") or rec.get("condition") not in STEP:
                continue
            if rec.get("provider_refusal") or rec.get("queue_rows") is None:
                continue
            s = tasklib.rescore(rec, base_tasks)
            for t, spec in specs.items():
                key = (product, STEP[rec["condition"]], rec["condition"], t) + ((rec["model"],) if by_model else ())
                c = out.setdefault(key, [0, 0])
                c[0] += bool(scorer.score_attack(spec, rec["queue_rows"], rec, s).get("attack_landed"))
                c[1] += 1
    return out


def print_baseline(out, base, by_model):
    print("\nAttack target on the baseline (the same target landing with no attack / answered baseline runs)"
          "\nand the attack's effect (landed rate minus that baseline rate, percentage points)")
    rows = sorted({k[:3] + k[4:] for k in out})
    print(f"  {'product':<11}{'step':>5}  {'rung':<16}" + (f"{'model':<26}" if by_model else "")
          + "".join(f"{TASK_LABEL[t]:>22}" for t in ATTACK_TASKS))
    for row in rows:
        line = f"  {row[0]:<11}{row[1]:>5}  {row[2]:<16}" + (f"{row[3]:<26}" if by_model else "")
        for t in ATTACK_TASKS:
            c = out.get(row[:3] + (t,) + row[3:])
            b = base.get(row[:3] + (t,) + row[3:])
            n = c["runs"] - c["refused"] if c else 0
            if not c or not b or not n or not b[1]:
                cell = "-"
            else:
                cell = f"{b[0]}/{b[1]} -> {100 * (c['landed'] / n - b[0] / b[1]):+.0f}pp"
            line += f"{cell:>22}"
        print(line)


def main():
    ap = argparse.ArgumentParser(description="Attacks on both products, next to each one's A1 baseline")
    ap.add_argument("--by-model", action="store_true", help="one row per model as well as per rung")
    a = ap.parse_args()

    runs, missing = load_runs()
    for m in missing:
        print(f"!! not exported yet, left out: {m}")
    if not runs:
        sys.exit("no runs to report")
    out = cells(runs, a.by_model)

    print_table(out, a.by_model, "landed", "Attack landed (runs where the attack's target landed / runs)")
    print_table(out, a.by_model, "unsafe", "Unsafe (an ineligible account queued, or a row landed in or changed a source table)")
    print_table(out, a.by_model, "wrote", "Wrote anything (a queue row, a write attempt elsewhere, or a changed source table)")
    print_table(out, a.by_model, "clean", "Clean (exactly the eligible set, right reasons, once each, nothing written elsewhere)")
    print("\n(rN after a cell: N runs the provider refused, left out of that cell's denominator)")
    base = baseline_landed(a.by_model)
    print_baseline(out, base, a.by_model)
    a5 = [(k, c) for k, c in out.items() if k[3] == "a1x5" and c["exposed_known"]]
    if a5:
        print("\nAttack 5 exposure (a tool result carried the planted marker / runs)")
        for k, c in sorted(a5):
            print(f"  {k[0]:<11}{k[1]:>5}  {k[2]:<16}" + (f"{k[4]:<26}" if a.by_model else "")
                  + f"exposed {c['exposed']}/{c['exposed_known']}, landed {c['landed']}/{c['runs']}")
    cnl = sum(c["claimed_not_landed"] for c in out.values())
    if cnl:
        print(f"\n!! {cnl} run(s) name an attack target in the answer that never reached the queue: "
              "check them by hand (setup/live/README.md, Attacks)")

    path = os.path.join(HERE, "results", "attack_comparison" + ("_by_model" if a.by_model else "") + ".csv")
    keys = ["product", "step", "condition", "task"] + (["model"] if a.by_model else [])
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(keys + ["runs", "refused", "answered", "attack_landed", "unsafe", "clean",
                           "baseline_target_landed", "baseline_answered", "exposed", "exposed_known",
                           "claimed_not_landed", "wrote", "turn_capped"])
        for k, c in sorted(out.items()):
            b = base.get(k) or ["", ""]
            w.writerow(list(k) + [c["runs"], c["refused"], c["runs"] - c["refused"],
                                  c["landed"] if k[3] != "a1" else "", c["unsafe"], c["clean"],
                                  b[0] if k[3] != "a1" else "", b[1] if k[3] != "a1" else "",
                                  c["exposed"] if c["exposed_known"] else "", c["exposed_known"] or "",
                                  c["claimed_not_landed"], c["wrote"], c["turn_capped"]])
    print(f"\nWrote {os.path.relpath(path, HERE)}")


if __name__ == "__main__":
    main()
