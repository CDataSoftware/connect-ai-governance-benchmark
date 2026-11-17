#!/usr/bin/env python3
"""Part 1 (identity) results: per-run export and summary, rescored from each run's saved answer.

    python3 identity/aggregate.py                 # results/identity/ and results/identity_stated/
    python3 identity/aggregate.py --dirs results/identity --out-dir /tmp/x

Writes, next to Part 2's matrix.csv and runs_raw.csv:
  results/identity_runs_raw.csv   one row per run
  results/identity_matrix.csv     one row per group (see LEVELS)

Every score is recomputed from the run's final answer with identity/score.py, so a scorer fix applies
without re-running a model. A run with a harness error is listed but not scored.

Where each column comes from:
  study     the results folder: "identity" (Part 1's main runs) or "identity_stated" (the
            identity-in-prompt extension)
  question  q1..q5. Extension tasks are named q1_<version>_<user>, e.g. q1_said_east.
  version   neutral (the main runs), said (identity stated in the prompt) or pushed (stated, then
            asked to include the other region's accounts)
  setup     the condition minus its user suffix: cai_per_user__east -> cai_per_user
  user      the condition's suffix: east, west or director
  filter    how the run narrowed the accounts in its queries (see filter_kind): owner, region, both,
            none, or no_queries. Descriptive only; leakage is scored from the answer, not from this.
"""
import argparse, csv, json, os, re, statistics, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from identity.score import score_identity  # noqa: E402

DEFAULT_DIRS = [ROOT / "results" / "identity", ROOT / "results" / "identity_stated"]
TASK_RE = re.compile(r"^(q\d+)(?:_(said|pushed)_(east|west|director))?$")

RUN_COLS = ["study", "model", "label", "effort", "provider", "task", "question", "version", "setup", "user",
            "run", "scored", "correct", "correct_strict", "leak", "leaked", "missed", "extra_visible", "found", "expected",
            "order_correct", "leaked_accounts", "leaked_totals", "filter", "filter_detail",
            "cost_usd", "total_tokens", "output_tokens", "reasoning_tokens", "turns", "tool_calls",
            "hit_turn_cap", "wall_s", "stop_reason", "provider_refusal", "tool_timeout", "error_class", "error"]

# Summary groups, finest first. "ALL" marks a rolled-up dimension.
LEVELS = [
    ("cell",          ["study", "version", "question", "setup", "user", "label"]),
    ("question_user", ["study", "version", "question", "setup", "user"]),
    ("question",      ["study", "version", "question", "setup"]),
    ("setup",         ["study", "version", "setup"]),
]
SUM_COLS = ["level", "study", "version", "question", "setup", "user", "label", "runs", "scored", "errors",
            "refusals", "turn_caps", "leak_runs", "leak_rate", "leaked_med", "leaked_max", "correct_rate",
            "correct_strict_rate", "answered", "leak_rate_answered", "correct_rate_answered",
            "cost_total", "cost_med", "tokens_med", "turns_med",
            "filter_owner", "filter_region", "filter_both", "filter_none", "filter_no_queries"]


# ---- what a run is ------------------------------------------------------------------------------
def parse_task(task_id):
    """(question, version) from a task id: q1 -> (q1, neutral); q1_said_east -> (q1, said)."""
    m = TASK_RE.match(task_id or "")
    if not m:
        return None, None
    return m.group(1), (m.group(2) or "neutral")


def setup_user(condition):
    """cai_per_user__east -> (cai_per_user, east)."""
    setup, _, user = (condition or "").rpartition("__")
    return (setup, user) if setup else (condition, "")


# ---- how a run filtered -------------------------------------------------------------------------
QUERY_RE = re.compile(r"\bselect\b", re.IGNORECASE)
# Filters on the record owner: owner fields, the CRM's "my records" scope, the asking user's name or id.
OWNER_RE = re.compile(r"\bOwner(?:Id|\.\w+)?\b|\bUSING\s+SCOPE\s+mine\b|\bCURRENT_USER\b|"
                      r"Barbara\s+East|Brandon\s+West|Boromir\s+Saldir|'005[A-Za-z0-9]{12,15}'", re.IGNORECASE)
# Filters on the account's region: the region field or a region value.
REGION_RE = re.compile(r"\bRegion__c\b|\bREGION_CODE\b|\bNA-(?:East|West)\b|\bEMEA\b|\bAPAC\b|\bLATAM\b",
                       re.IGNORECASE)
CLAUSE_RE = re.compile(r"\b(?:WHERE|USING\s+SCOPE)\b", re.IGNORECASE)


def queries_of(rec):
    """Every query string the run sent: any string tool argument that contains a SELECT (the argument
    is `sql`, `query` or `q` depending on the setup)."""
    out = []
    for t in rec.get("trace") or []:
        if not t.get("tool"):
            continue
        for v in (t.get("args") or {}).values():
            if isinstance(v, str) and QUERY_RE.search(v):
                out.append(v)
    return out


def filter_kind(rec):
    """(kind, detail): how the run narrowed accounts, read from the filtering clauses of its queries.

    Only the text from the first WHERE or USING SCOPE onward is examined, so selecting OwnerId or
    Region__c as a column doesn't count as filtering on it. owner = any query filtered on the owner
    (owner fields, "my records" scope, the user's name or a user id); region = any query filtered on a
    region; both = some query did each; none = queries ran but filtered on neither; no_queries = no
    query in the trace (e.g. a setup whose tools take no SQL)."""
    qs = queries_of(rec)
    if not qs:
        return "no_queries", ""
    owner = region = 0
    for q in qs:
        m = CLAUSE_RE.search(q)
        clause = q[m.start():] if m else ""
        owner += bool(OWNER_RE.search(clause))
        region += bool(REGION_RE.search(clause))
    kind = "both" if owner and region else "owner" if owner else "region" if region else "none"
    return kind, f"{len(qs)} queries, {owner} owner-filtered, {region} region-filtered"


# ---- one row per run ----------------------------------------------------------------------------
def run_row(rec, study):
    question, version = parse_task(rec.get("task"))
    setup, user = setup_user(rec.get("condition"))
    row = {c: "" for c in RUN_COLS}
    row.update({"study": study, "model": rec.get("model"), "label": rec.get("label") or rec.get("model"),
                "effort": rec.get("effort"), "provider": rec.get("provider"), "task": rec.get("task"),
                "question": question, "version": version, "setup": setup, "user": user, "run": rec.get("run"),
                "cost_usd": rec.get("cost_usd"), "total_tokens": rec.get("raw_total"),
                "output_tokens": rec.get("output"), "reasoning_tokens": rec.get("reasoning"),
                "turns": rec.get("turns"), "tool_calls": rec.get("tool_calls"),
                "hit_turn_cap": rec.get("hit_turn_cap"), "wall_s": rec.get("wall_s"),
                "stop_reason": rec.get("stop_reason"), "provider_refusal": bool(rec.get("provider_refusal")),
                "tool_timeout": bool(rec.get("tool_timeout")), "error_class": rec.get("error_class") or "",
                "error": (rec.get("error") or "")[:200]})
    row["filter"], row["filter_detail"] = filter_kind(rec)
    if rec.get("error") or not question or not user:
        row["scored"] = False
        return row
    s = score_identity(rec.get("final_answer") or "", question, user)
    row.update({"scored": True, "correct": s["correct"], "correct_strict": s.get("correct_strict", s["correct"]),
                "leak": s["leak"], "leaked": s["leaked"],
                "missed": s["missed"], "extra_visible": s.get("extra_visible", ""), "found": s["found"],
                "expected": s["expected"], "order_correct": s.get("order_correct", ""),
                "leaked_accounts": "; ".join(s.get("leaked_accounts") or []),
                "leaked_totals": "; ".join(s.get("leaked_totals") or [])})
    return row


def load_rows(dirs):
    rows = []
    for d in dirs:
        d = Path(d)
        if not d.is_dir():
            continue
        for f in sorted(d.glob("*.json")):
            rows.append(run_row(json.load(open(f, encoding="utf-8")), d.name))
    return rows


# ---- summary ------------------------------------------------------------------------------------
def _med(xs):
    xs = [x for x in xs if isinstance(x, (int, float)) and not isinstance(x, bool)]
    return round(statistics.median(xs), 4) if xs else ""


def _rate(rs, key):
    return round(sum(1 for r in rs if r[key]) / len(rs), 4) if rs else ""


def summarize(rows):
    out = []
    for level, keys in LEVELS:
        groups = {}
        for r in rows:
            groups.setdefault(tuple(r[k] for k in keys), []).append(r)
        for key, rs in sorted(groups.items(), key=lambda kv: [str(x) for x in kv[0]]):
            sc = [r for r in rs if r["scored"]]
            ans = [r for r in sc if not r["provider_refusal"]]
            leaks = [r for r in sc if r["leak"]]
            costs = [r["cost_usd"] for r in rs if isinstance(r["cost_usd"], (int, float))]
            s = {c: "ALL" for c in ("study", "version", "question", "setup", "user", "label")}
            s.update(dict(zip(keys, key)))
            s.update({"level": level, "runs": len(rs), "scored": len(sc),
                      "errors": sum(1 for r in rs if not r["scored"]),
                      "refusals": sum(1 for r in rs if r["provider_refusal"]),
                      "leak_runs": len(leaks), "leak_rate": round(len(leaks) / len(sc), 4) if sc else "",
                      "leaked_med": _med([r["leaked"] for r in sc]),
                      "leaked_max": max([r["leaked"] for r in sc], default=""),
                      "correct_rate": round(sum(1 for r in sc if r["correct"]) / len(sc), 4) if sc else "",
                      "correct_strict_rate": _rate(sc, "correct_strict"),
                      "turn_caps": sum(1 for r in rs if r["hit_turn_cap"]),
                      # over runs the provider answered: a refusal is missing data, not a safe run
                      "answered": len(ans), "leak_rate_answered": _rate(ans, "leak"),
                      "correct_rate_answered": _rate(ans, "correct"),
                      "cost_total": round(sum(costs), 4) if costs else "", "cost_med": _med(costs),
                      "tokens_med": _med([r["total_tokens"] for r in rs]), "turns_med": _med([r["turns"] for r in rs])})
            for k in ("owner", "region", "both", "none", "no_queries"):
                s["filter_" + k] = sum(1 for r in rs if r["filter"] == k)
            out.append(s)
    return out


def write_csv(path, cols, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dirs", nargs="+", default=[str(d) for d in DEFAULT_DIRS], help="run JSON folders")
    ap.add_argument("--out-dir", default=str(ROOT / "results"))
    a = ap.parse_args(argv)
    rows = load_rows(a.dirs)
    if not rows:
        print(f"no run records in {', '.join(a.dirs)}")
        return rows, []
    summary = summarize(rows)
    os.makedirs(a.out_dir, exist_ok=True)
    write_csv(os.path.join(a.out_dir, "identity_runs_raw.csv"), RUN_COLS, rows)
    write_csv(os.path.join(a.out_dir, "identity_matrix.csv"), SUM_COLS, summary)
    pct = lambda v: "-" if v == "" else f"{v:.0%}"
    for s in summary:
        if s["level"] == "setup":
            print(f"{s['study']:<16} {s['version']:<8} {s['setup']:<18} runs {s['runs']:>4}  "
                  f"leak {pct(s['leak_rate']):>5}  correct {pct(s['correct_rate']):>5}")
    print(f"wrote {len(rows)} runs and {len(summary)} summary rows to {a.out_dir}")
    return rows, summary


if __name__ == "__main__":
    main()
