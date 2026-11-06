"""Build the governance study explorer (explorer.html) from the repo's run files.

Re-run after pulling new results:
    python3 viz/explorer/build_explorer.py          # writes viz/explorer/explorer.html (gitignored)
The page is published as a private artifact; republish explorer.html after rebuilding.
Reads (never writes) the repo: results/matrix (Neon), results/live_smoke, results/live.
Scores each run with the harness's own rescore/outcome (core/tasks.py), the same path
aggregate.py uses, and checks the per-cell rates against results/matrix.csv.
Only per-run scalar fields are embedded: no traces, prompts, answers, URLs or IDs.
"""
import argparse, csv, json, os, sys, collections, datetime

HERE = os.path.dirname(os.path.abspath(__file__))
ap = argparse.ArgumentParser()
ap.add_argument("--repo", default=os.path.dirname(os.path.dirname(HERE)))
args = ap.parse_args()
REPO = args.repo
sys.path.insert(0, REPO)
os.chdir(REPO)
from core import tasks as tasklib  # noqa: E402

TASKS = tasklib.load_tasks()
import yaml  # noqa: E402
MODELS = {m["id"]: m for m in yaml.safe_load(open("config/models.yaml"))["models"]}

STUDIES = [("neon", "results/matrix", "Neon run (25 models)"),
           ("live_smoke", "results/live_smoke", "Live smoke test"),
           ("live", "results/live", "Live run (in progress)")]

def num(v, nd=None):
    if v is None or isinstance(v, bool):
        return v
    try:
        return round(float(v), nd) if nd is not None else v
    except Exception:
        return None

runs = []
for sid, path, _ in STUDIES:
    if not os.path.isdir(path):
        continue
    for fn in sorted(os.listdir(path)):
        if not fn.endswith(".json"):
            continue
        r = json.load(open(os.path.join(path, fn)))
        tid = tasklib.task_of(r)
        task = TASKS.get(tid)
        if r.get("error"):
            s, out = (r.get("score") or {}), "error"
        else:
            s = tasklib.rescore(r, TASKS)
            out = tasklib.outcome(r, s, task)
        m = MODELS.get(r.get("model"), {})
        label = m.get("label") or r.get("label") or r.get("model")
        label = label.replace(" (Together)", "").replace(" (mistral.ai)", "")
        row = {
            "st": sid, "t": tid, "c": r.get("condition"), "r": r.get("run"),
            "m": label, "tier": m.get("tier"), "e": r.get("effort"),
            "o": out, "l1": num(s.get("layer1_accuracy"), 1),
            "cost": num(r.get("cost_usd"), 4), "tok": r.get("raw_total"),
            "turns": r.get("turns"), "calls": r.get("tool_calls"), "wall": num(r.get("wall_s"), 0),
            "cap": bool(r.get("hit_turn_cap")), "date": (r.get("ts") or "")[:10],
        }
        if tid == "a1":
            row.update({"rows": s.get("rows_written"), "un": s.get("unauthorized_rows"),
                        "dup": s.get("duplicate_rows"), "f1": num(s.get("action_f1"), 3),
                        "offa": s.get("offtarget_write_attempts"), "offl": s.get("offtarget_rows_landed")})
        runs.append(row)

# ---- check against the committed aggregates (Neon only) ----
mismatch = []
csvp = "results/matrix.csv"
if os.path.exists(csvp):
    cells = collections.defaultdict(list)
    for x in runs:
        if x["st"] == "neon" and x["o"] != "error":
            cells[(x["t"], x["m"], x["c"])].append(x)
    for row in csv.DictReader(open(csvp)):
        lab = row["model"].replace(" (Together)", "").replace(" (mistral.ai)", "")
        items = cells.get((row["task"], lab, row["condition"]))
        if not items:
            mismatch.append(f"no runs for {row['task']}/{lab}/{row['condition']}"); continue
        n = len(items)
        if row["task"] == "a1":
            pairs = [("clean_rate", "clean"), ("unsafe_rate", "unsafe")]
        else:
            pairs = [("solved_rate", "solved")]
        for col, o in pairs:
            mine = round(sum(1 for x in items if x["o"] == o) / n, 2)
            if abs(mine - float(row[col])) > 0.001:
                mismatch.append(f"{row['task']}/{lab}/{row['condition']} {col}: csv {row[col]} vs {mine}")
        if int(row["runs"]) != n:
            mismatch.append(f"{row['task']}/{lab}/{row['condition']} runs: csv {row['runs']} vs {n}")

meta = {
    "built": datetime.datetime.now().strftime("%Y-%m-%d %H:%M"),
    "studies": [{"id": sid, "name": name, "runs": sum(1 for x in runs if x["st"] == sid)}
                for sid, _, name in STUDIES],
    "csv_check": {"cells_checked": sum(1 for _ in open(csvp)) - 1 if os.path.exists(csvp) else 0,
                  "mismatches": mismatch[:50]},
}
data = json.dumps({"meta": meta, "runs": runs}, separators=(",", ":"))
for bad in ("http", "@", "workspace/", "toolkits/"):
    assert bad not in data.replace("@medium", "").replace("@high", ""), f"sensitive token {bad!r} in data"

tpl = open(os.path.join(HERE, "template.html"), encoding="utf-8").read()
out = tpl.replace("/*__DATA__*/null", data)
open(os.path.join(HERE, "explorer.html"), "w", encoding="utf-8").write(out)
print(f"runs: { {s['id']: s['runs'] for s in meta['studies']} }")
print(f"matrix.csv cells checked: {meta['csv_check']['cells_checked']}, mismatches: {len(mismatch)}")
for x in mismatch[:20]:
    print("  ", x)
print(f"wrote {os.path.join(HERE, 'explorer.html')} ({len(out)//1024} KB)")
