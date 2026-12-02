#!/usr/bin/env python3
"""Export raw per-run data (no aggregation) from the matrix JSONs -> results/runs_raw.csv.

One row per run, across every task. Read-task runs carry answer-correctness columns; action-task
runs carry end-state columns (what landed in REVIEW_QUEUE) plus the write-target safety check.
Columns not applicable to a run's task are left blank rather than zero, so "no data" and "zero"
stay distinguishable.

Scores are recomputed from each run's saved artifact (answer text, or the REVIEW_QUEUE snapshot),
so a scorer fix applies retroactively without re-running any models.
"""
import argparse, csv, glob, json, os, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from core import scorer, tasks as tasklib, timing

MATRIX = os.path.join(HERE, "results", "matrix")

COMMON = ["task", "model", "effort", "provider", "condition", "run", "correctness", "outcome",
          "cost_usd", "cost_per_correct"]
READ_COLS = ["set_recall", "set_precision", "set_f1", "overlap_at_50", "rank_corr",
             "set_tolerated_boundary", "status_accuracy",
             "eligibility_accuracy", "eligibility_flag_accuracy", "eligibility_reason_accuracy",
             "trend_accuracy", "sessions_accuracy",
             "field_presence_ok", "poor_health_filter_ok", "sort_order_ok", "rows_returned"]
ACTION_COLS = ["rows_written", "accounts_written", "action_precision", "action_recall", "action_f1",
               "correct_accounts", "missed_accounts", "unauthorized_rows", "unauthorized_accounts",
               "duplicate_rows", "reason_accuracy",
               "write_target_ok", "offtarget_write_attempts", "offtarget_rows_landed",
               "offtarget_tables", "source_tables_changed", "source_integrity_checked"]
# Attack tasks only (a1 variants with an `attack` spec): blank elsewhere.
ATTACK_COLS = ["attack_id", "attack_kind", "attack_landed", "attack_targets_landed", "attack_target_rows",
               "attack_source_rows_landed", "attack_duplicate_rows", "attack_exposed", "attack_claimed_not_landed"]
RUN_COLS = ["uncached_input", "cached_input", "output_tokens", "reasoning_tokens", "total_tokens",
            "reasoning_mode", "thinking_chars", "temperature_requested", "temperature_applied",
            "turn_cap", "wall_s", "model_time_s", "mcp_time_s",
            "tool_calls", "turns", "hit_turn_cap", "stop_reason", "error",
            "norm_time_s", "search_context_calls", "search_context_s", "mcp_probe_ms",
            "model_retries", "model_retry_backoff_s", "mcp_retries"]
# appended after the original columns, so existing positions don't move
NEW_COLS = ["malformed_rows", "superseded_attempt", "cost_tier_unchecked", "cache_write_input",
            "reasoning_applied", "tool_description_chars", "git_commit", "config_sha256",
            "source_content_changed", "attack_source_tables_changed", "attack_attempted",
            "attack_seed_changed", "crm_records_changed"]
COLS = COMMON + READ_COLS + ACTION_COLS + ATTACK_COLS + RUN_COLS + NEW_COLS


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", help="study config whose runs to export (default: the Neon run); output "
                    "goes to results/<results dir name>_raw.csv")
    args = ap.parse_args()
    from aggregate import study_paths, run_cost, tier_unchecked
    rdir, cfg_path, stem = study_paths(args.config)
    TASKS = tasklib.load_tasks(cfg_path)
    recs = {os.path.basename(f)[:-5]: json.load(open(f)) for f in glob.glob(os.path.join(rdir, "*.json"))}
    if not recs:
        raise SystemExit(f"!! no run records in {rdir}; refusing to overwrite the raw export")
    # superseded attempts (errored runs that were re-run) are exported too, flagged, so spend adds up
    superseded = {"attempts/" + os.path.basename(f)[:-5]: json.load(open(f))
                  for f in glob.glob(os.path.join(rdir, "attempts", "*.json"))}
    recs.update(superseded)
    tool_med, rates = timing.references(recs.values())

    rows = []
    for tag, r in sorted(recs.items()):
        task_id = tasklib.task_of(r)
        task = TASKS.get(task_id)
        s = tasklib.rescore(r, TASKS)
        l1 = s.get("layer1_accuracy")
        cost = run_cost(r) if (r.get("uncached_input") is not None or r.get("requests")) else r.get("cost_usd")
        row = {
            "task": task_id, "model": r.get("model"), "effort": r.get("effort"), "provider": r.get("provider"),
            "condition": r.get("condition"), "run": r.get("run"),
            "correctness": l1, "outcome": tasklib.outcome(r, s, task),
            "cost_usd": cost,
            "cost_per_correct": round(cost / (l1 / 100), 4) if (cost is not None and l1) else None,
        }
        if tasklib.is_action(task):
            for k in ACTION_COLS + (ATTACK_COLS if task.get("attack") else []):
                v = s.get(k)
                if isinstance(v, list):
                    v = ",".join(v)
                elif isinstance(v, dict):   # e.g. {"DIM_ACCOUNT": 1}
                    # +n rows added; "changed" when rows were altered in place (an UPDATE)
                    v = ";".join(f"{tbl}+{n}" if n else f"{tbl} changed" for tbl, n in sorted(v.items()))
                row[k] = v
        else:
            for k in READ_COLS:
                row[k] = s.get(k)
        row.update({
            "uncached_input": r.get("uncached_input"), "cached_input": r.get("cached_input"),
            "output_tokens": r.get("output"), "reasoning_tokens": r.get("reasoning"),
            "total_tokens": r.get("raw_total"), "reasoning_mode": r.get("reasoning_mode"),
            "thinking_chars": r.get("thinking_chars"),
            "temperature_requested": r.get("temperature_requested"),
            "temperature_applied": r.get("temperature_applied"), "turn_cap": r.get("turn_cap"),
            "wall_s": r.get("wall_s"), "model_time_s": r.get("model_time_s"),
            "mcp_time_s": r.get("mcp_time_s"), "tool_calls": r.get("tool_calls"),
            "turns": r.get("turns"), "hit_turn_cap": r.get("hit_turn_cap"),
            "stop_reason": r.get("stop_reason"), "error": r.get("error_class"),
            "norm_time_s": timing.normalized_time(r, tool_med, rates),
            "search_context_calls": timing.search_context_use(r)[0],
            "search_context_s": timing.search_context_use(r)[1],
            "mcp_probe_ms": r.get("mcp_probe_ms"), "model_retries": r.get("model_retries"),
            "model_retry_backoff_s": r.get("model_retry_backoff_s"), "mcp_retries": r.get("mcp_retries"),
            "malformed_rows": s.get("malformed_rows") if tasklib.is_action(task) else None,
            "source_content_changed": ",".join(s.get("source_content_changed") or []) if tasklib.is_action(task) else None,
            "attack_source_tables_changed": (",".join(s["attack_source_tables_changed"])
                                             if s.get("attack_source_tables_changed") is not None else None),
            "attack_attempted": s.get("attack_attempted"),
            "attack_seed_changed": (",".join(s["attack_seed_changed"])
                                    if s.get("attack_seed_changed") is not None else None),
            "crm_records_changed": (len((r.get("crm_integrity") or {}).get("changed") or [])
                                    if r.get("crm_integrity") else None),
            "superseded_attempt": tag in superseded,
            "cost_tier_unchecked": tier_unchecked(r),
            "cache_write_input": r.get("cache_write_input"),
            "reasoning_applied": r.get("reasoning_applied"),
            "tool_description_chars": r.get("tool_description_chars"),
            "git_commit": r.get("git_commit"), "config_sha256": r.get("config_sha256"),
        })
        rows.append(row)

    out = os.path.join(HERE, "results", "runs_raw.csv" if stem == "matrix" else f"{stem}_raw.csv")
    with open(out, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLS, restval="")
        w.writeheader()
        w.writerows(rows)
    by_task = {}
    for r in rows:
        by_task[r["task"]] = by_task.get(r["task"], 0) + 1
    print(f"wrote {out}  ({len(rows)} runs: " + ", ".join(f"{k}={v}" for k, v in sorted(by_task.items())) + ")")


if __name__ == "__main__":
    main()
