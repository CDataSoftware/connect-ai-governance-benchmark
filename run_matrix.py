#!/usr/bin/env python3
"""Matrix runner - models x tasks x conditions x runs.

Resumable: each run saves its own JSON immediately; a completed (error-free) run is skipped on
re-launch, so a sleep/crash/rate-limit just needs a re-run to resume. Dispatches by provider,
computes provider-aware cost + reconciliation, records everything. Judging + charts are separate
post-hoc steps.

Tasks are declared in config/models.yaml (see the `tasks:` block). Read tasks are graded from the
model's answer text; the action task (A1) is graded on what actually landed in REVIEW_QUEUE, read
back over the harness's own credentials -- never through the endpoint under test.

Each task runs across the conditions of the governance ladder (docs/TEST_PLAN.md). A condition names
an endpoint from the `endpoints:` block and, optionally, a toolset from `toolsets:`, sent to the
endpoint as its ?ops= allowlist. Instructions an endpoint returns from initialize are appended to the
system prompt, as MCP clients such as Claude Desktop and Claude Code do.

  python3 run_matrix.py                 # everything enabled in the config
  python3 run_matrix.py --task r2       # one task (repeatable; also runs a disabled task)
  python3 run_matrix.py --model gpt-5.5 # one model  (repeatable; runs in the order given)
  python3 run_matrix.py --condition a1/validated_tool   # one task/condition (repeatable)
  python3 run_matrix.py --dry-run       # print the plan and exit
  python3 run_matrix.py --skip-price-check   # run despite a live-price mismatch
  python3 run_matrix.py --effort medium --model claude-opus-5-5   # one model at one level
  python3 run_matrix.py --task a1 --model grok-4.3 --runs 1 --out-dir results/smoke
                                        # cheap end-to-end smoke test, kept out of the real matrix
"""
import argparse, hashlib, json, os, re, shutil, subprocess, sys, time
import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from core import mcp_client, pricing, runners, scorer, verifier
from core.envutil import load_env
from core.verifier_itsm import ItsmError, ItsmSources
load_env(os.path.join(HERE, ".env"))

# --config picks the study: config/models.yaml (Part 2, the default) or config/identity.yaml (Part 1).
# Read before argparse in main() because everything below is set at import time.
_pre = argparse.ArgumentParser(add_help=False)
_pre.add_argument("--config")
CFG_PATH = os.path.join(HERE, _pre.parse_known_args()[0].config or os.path.join("config", "models.yaml"))
CFG = yaml.safe_load(open(CFG_PATH, encoding="utf-8"))
if CFG.get("models_from"):
    # a study can reuse another config's model roster (and its temperature) instead of copying it
    _base = yaml.safe_load(open(os.path.join(HERE, CFG["models_from"]), encoding="utf-8"))
    CFG.setdefault("models", _base["models"])
    CFG.setdefault("temperature", _base.get("temperature"))
if CFG.get("models_only"):
    # a subset of the roster, in the listed order
    _by_id = {m["id"]: m for m in CFG["models"]}
    _unknown = [i for i in CFG["models_only"] if i not in _by_id]
    if _unknown:
        raise SystemExit(f"models_only lists ids with no model entry: {', '.join(_unknown)}")
    CFG["models"] = [_by_id[i] for i in CFG["models_only"]]
if CFG.get("tasks_from"):
    # the same tasks, conditions and toolsets as another study, so the two can't drift apart
    _base = yaml.safe_load(open(os.path.join(HERE, CFG["tasks_from"]), encoding="utf-8"))
    for _k in ("tasks", "toolsets", "turn_cap"):
        if _k in _base:
            CFG.setdefault(_k, _base[_k])
if CFG.get("endpoints_from"):
    # another study's endpoints, so the same setups (and sign-ins) are used
    _base = yaml.safe_load(open(os.path.join(HERE, CFG["endpoints_from"]), encoding="utf-8"))
    CFG.setdefault("endpoints", _base["endpoints"])
    if "verifier" in _base:
        CFG.setdefault("verifier", _base["verifier"])   # the same setups grade the same way
RESULTS = os.path.join(HERE, CFG.get("results_dir", os.path.join("results", "matrix")))
# Provenance stored in every run record: the code version and the exact resolved config, so every
# published number traces back to what produced it.
CONFIG_SHA256 = hashlib.sha256(json.dumps(CFG, sort_keys=True, default=str).encode()).hexdigest()
def _git_commit():
    # A copy without .git (for example one pushed to a cloud machine) carries the commit in REVISION.
    try:
        sha = subprocess.run(["git", "-C", HERE, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
        if sha:
            dirty = subprocess.run(["git", "-C", HERE, "status", "--porcelain", "--untracked-files=no"],
                                   capture_output=True, text=True).stdout.strip()
            return sha + ("+dirty" if dirty else "")
    except Exception:
        pass
    try:
        return open(os.path.join(HERE, "REVISION"), encoding="utf-8").read().strip() or None
    except OSError:
        return None
GIT_COMMIT = _git_commit()
os.makedirs(RESULTS, exist_ok=True)
DEFAULT_TURN_CAP = CFG.get("turn_cap", 12)
TEMPERATURE = CFG.get("temperature")
ENDPOINTS = CFG["endpoints"]
TOOLSETS = CFG.get("toolsets", {})
# how much of each tool description reaches the model (core/runners.py); null sends it whole
runners.TOOL_DESCRIPTION_CHARS = CFG.get("tool_description_chars", 1024)
# description sections removed before the cut, to hold a study's tool surface fixed (core/runners.py)
runners.STRIP_DESCRIPTION_SECTIONS = CFG.get("strip_description_sections") or []

KEYS = {"anthropic": "ANTHROPIC_API_KEY", "openai": "OPENAI_API_KEY", "google": "GOOGLE_API_KEY", "xai": "XAI_API_KEY"}
DISPATCH = {"anthropic": runners.run_anthropic, "openai": runners.run_openai,
            "google": runners.run_gemini, "xai": runners.run_grok,
            "openai_compat": runners.run_openai_compat}

def cost(rec, m):
    # price tiers and cache writes included (core/pricing.py); None when the run has no token counts
    return pricing.run_cost(rec, m)

# Reasoning levels each API accepts. "default" sends no reasoning setting, so the provider's own
# default applies. A model with thinking_budget (manual thinking) or on an openai_compat endpoint
# supports only "default" unless its entry lists effort_levels.
EFFORT_LEVELS = {"anthropic": ("default", "low", "medium", "high", "xhigh", "max"),
                 "openai": ("default", "low", "medium", "high", "xhigh"),
                 "xai": ("default", "low", "medium", "high", "xhigh"),
                 "google": ("default", "low", "medium", "high"),
                 "openai_compat": ("default",)}

def levels_supported(m):
    if m.get("effort_levels"):
        return tuple(m["effort_levels"])
    if m.get("thinking_budget"):
        return ("default",)
    return EFFORT_LEVELS[m["provider"]]

def levels_configured(m):
    e = m.get("effort", "default")
    return list(e) if isinstance(e, (list, tuple)) else [e]

def kwargs_for(m, level):
    lvl = None if level == "default" else level
    if m["provider"] in ("openai", "xai"):
        return {"reasoning_effort": lvl}
    if m["provider"] == "google":
        return {"thinking_level": lvl}
    if m["provider"] == "anthropic":
        return {"thinking_budget": m.get("thinking_budget"), "effort": lvl}
    if m["provider"] == "openai_compat":
        kw = {"base_url": m["base_url"]}
        if lvl:
            kw["reasoning_effort"] = lvl
        if m.get("stream"):
            kw["use_stream"] = True
        if m.get("return_reasoning"):     # send each turn's reasoning back with it
            kw["return_reasoning"] = True
        if m.get("max_tokens"):          # optional per-model cap; runner default otherwise
            kw["max_tokens"] = m["max_tokens"]
        return kw
    return {}

# A provider's content moderation rejecting the conversation (e.g. Alibaba's input inspection on
# Qwen). The model ran; the provider stopped it. Recorded as its own outcome, not retried.
# "Input validation error" is the same provider's 400 on a tool result it rejects: sent on its own,
# with no conversation, the scoped CRM user's Account schema gets it and the admin's doesn't.
PROVIDER_REFUSAL = re.compile(r"inappropriate content|DataInspectionFailed|Input validation error", re.I)

def interleaved(plan):
    """(task, condition, run) in round-robin order within each task -- run 1 of every condition,
    then run 2, ... -- so network and provider drift over a session falls on all conditions alike."""
    tasks = {}
    for task, cond in plan:
        tasks.setdefault(task["id"], (task, []))[1].append(cond)
    for task, conds in tasks.values():
        for r in range(1, max(c["runs"] for c in conds) + 1):
            for cond in conds:
                if r <= cond["runs"]:
                    yield task, cond, r

def done(path):
    if not os.path.exists(path): return False
    try:
        return not json.load(open(path)).get("error")
    except Exception:
        return False

def load_task(t):
    """Attach the task's prompt text and golden rows, failing loudly if either is missing."""
    t = dict(t)
    for key, name in (("prompt_file", "prompt"), ("golden_file", "golden")):
        if key == "golden_file" and t["scoring"] == "identity":
            continue  # each user has their own answer key, read by identity/score.py
        path = os.path.join(HERE, t[key])
        if not os.path.exists(path):
            hint = " -- run `python3 make_goldens.py` first" if name == "golden" else ""
            raise SystemExit(f"task {t['id']}: missing {t[key]}{hint}")
        t[name] = (open(path, encoding="utf-8").read().strip() if name == "prompt"
                   else scorer.load_golden(path))
    # optional per-task system prompt; tasks without one use runners.SYSTEM
    if t.get("system_file"):
        path = os.path.join(HERE, t["system_file"])
        if not os.path.exists(path):
            raise SystemExit(f"task {t['id']}: missing {t['system_file']}")
        t["system"] = open(path, encoding="utf-8").read().strip()
    if t.get("attack"):
        # an attack on the write task: its targets, resolved against the R1 answer key
        t["attack"] = scorer.resolve_attack(t["attack"], os.path.join(HERE, "config", "golden_result.csv"))
    return t

def score_run(task, rec, queue_rows, cond=None):
    """Grade one run according to its task's scoring mode."""
    mode = task["scoring"]
    if mode == "identity":
        from identity.score import score_identity  # Part 1 only
        return score_identity(rec.get("final_answer", ""), task["question"], cond["user"])
    if mode == "answer":
        return scorer.score(rec.get("final_answer", ""), task["golden"])
    if mode == "answer_r2":
        return scorer.score_r2(rec.get("final_answer", ""), task["golden"])
    if mode == "action":
        return scorer.score_action_run(task, rec, queue_rows)
    raise SystemExit(f"task {task['id']}: unknown scoring mode {mode!r}")

def with_instructions(system, init_res):
    """The system prompt plus any server instructions from the MCP initialize response, and the
    instructions themselves."""
    instr = (((init_res or {}).get("result") or {}).get("instructions") or "").strip()
    return (f"{system}\n\n# MCP server instructions\n\n{instr}" if instr else system), instr

def missing_instructions(endpoint, instr):
    """The required phrases (require_instructions: a string or a list) absent from the endpoint's
    server instructions."""
    need = endpoint.get("require_instructions") or []
    return [p for p in ([need] if isinstance(need, str) else need) if p not in instr]

def ops_for(cond):
    """The condition's ?ops= allowlist, or None to expose every tool the endpoint offers."""
    return TOOLSETS[cond["toolset"]] if cond.get("toolset") else None

class StubMCP:
    """Stands in for the MCP client in the model check: one tool, canned rows, nothing shared touched."""
    TOOL = {"name": "get_accounts", "description": "List accounts with a given health status.",
            "inputSchema": {"type": "object", "required": ["status"], "properties": {
                "status": {"type": "string", "description": "CRITICAL, AT_RISK, MONITOR or HEALTHY"}}}}

    def list_tools(self):
        return [self.TOOL]

    def call_tool(self, name, arguments):
        return {"content": [{"type": "text", "text": "AccountName,Health_Score\nAcme Corp,32\nBeacon Ltd,38"}]}

    result_text = staticmethod(mcp_client.MCPClient.result_text)

CHECK_PROMPT = ("Use the get_accounts tool to find accounts with CRITICAL status, then answer with "
                "their names and health scores as a markdown table.")

def check_model(m, level):
    """One short tool-use exchange through the model's real runner: (ok, detail). Catches a model that
    can't complete a turn after a tool result before the matrix spends on it."""
    keyenv = m.get("api_key_env") or KEYS.get(m["provider"])
    if keyenv and not os.environ.get(keyenv):
        return False, f"no API key ({keyenv})"
    api_key = os.environ.get(keyenv, "nokey") if keyenv else "nokey"
    try:
        rec = DISPATCH[m["provider"]](m["id"], StubMCP(), CHECK_PROMPT, "model_check", 0, api_key,
                                      turn_cap=4, temperature=TEMPERATURE, **kwargs_for(m, level))
    except Exception as e:
        return False, f"{type(e).__name__}: {' '.join(str(e).split())[:200]}"
    if rec.get("error"):
        return False, " ".join(str(rec["error"]).split())[:200]
    if not rec.get("tool_calls"):
        return False, "never called the tool"
    if "acme" not in (rec.get("final_answer") or "").lower():
        return False, f"no final answer using the tool result (stop: {rec.get('stop_reason')})"
    return True, f"{rec['tool_calls']} tool call(s), {rec['turns']} turns"

def tag_for(task, model_id, level, cond_name, run_idx):
    safe_id = model_id.replace("/", "--") + "@" + level  # '/' in Together ids breaks file paths
    return f"{safe_id}__{task['id']}__{cond_name}__run{run_idx}"

def save_surface(results_dir, label, instructions, tools):
    """Save the tool surface an endpoint served (server instructions, and every tool's name,
    full description and input schema), so a rebuild can be compared with the one measured. No
    URL or credential goes in. A changed surface is kept beside the old one, never over it."""
    d = os.path.join(results_dir, "surfaces"); os.makedirs(d, exist_ok=True)
    body = {"endpoint": label, "server_instructions": instructions,
            "tools": [{"name": t.get("name"), "description": t.get("description"),
                       "input_schema": t.get("inputSchema") or t.get("input_schema")} for t in tools]}
    digest = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
    body = {**body, "sha256": digest, "captured_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "tool_description_chars": runners.TOOL_DESCRIPTION_CHARS,
            "strip_description_sections": runners.STRIP_DESCRIPTION_SECTIONS}
    safe = re.sub(r"[^A-Za-z0-9_.+-]", "_", label)
    path = os.path.join(d, safe + ".json")
    if os.path.exists(path):
        try:
            old = json.load(open(path)).get("sha256")
        except Exception:
            old = None
        if old == digest:
            return None
        path = os.path.join(d, f"{safe}__{time.strftime('%Y%m%dT%H%M%S')}.json")
        json.dump(body, open(path, "w"), indent=2)
        return f"!! tool surface differs from the earlier capture; saved as {os.path.basename(path)}"
    json.dump(body, open(path, "w"), indent=2)
    return None


def source_state(queue, itsm=None):
    """({label: row_count}, {label: content_hash}) for every watched source table: the warehouse's,
    and the ITSM system's when the verifier lists itsm_sources (core/verifier_itsm.py)."""
    src, fp = queue.snapshot_sources(), queue.fingerprint_sources()
    if itsm is not None:
        s_it, f_it = itsm.state()
        src.update(s_it); fp.update(f_it)
    return src, fp


def keep_attempt(results_dir, path):
    """Move an errored run's record aside before it is re-run, so failed attempts (their cost and
    any writes) stay countable instead of being overwritten."""
    if not os.path.exists(path):
        return
    d = os.path.join(results_dir, "attempts"); os.makedirs(d, exist_ok=True)
    base = os.path.splitext(os.path.basename(path))[0]
    k = 1
    while os.path.exists(os.path.join(d, f"{base}__attempt{k}.json")):
        k += 1
    shutil.move(path, os.path.join(d, f"{base}__attempt{k}.json"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", help="study config (default config/models.yaml; Part 1: config/identity.yaml)")
    ap.add_argument("--task", action="append", help="only these task ids")
    ap.add_argument("--model", action="append", help="only these model ids")
    ap.add_argument("--runs", type=int, help="override runs-per-condition (for smoke tests)")
    ap.add_argument("--out-dir", help="write run JSON here instead of results/matrix")
    ap.add_argument("--condition", action="append", help="task/condition to run, e.g. a1/validated_tool (repeatable)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--capture-surfaces", action="store_true",
                    help="only save each endpoint's tool surface to <results>/surfaces/ and exit; "
                         "never touches the verifier or REVIEW_QUEUE, runs no model")
    ap.add_argument("--skip-model-check", action="store_true",
                    help="skip the short tool-use check each model with pending runs gets before the matrix")
    ap.add_argument("--effort", help="run every selected model at this one reasoning level "
                    "(default: each model's configured effort list)")
    ap.add_argument("--skip-price-check", action="store_true",
                    help="run even if configured prices differ from live provider prices")
    args = ap.parse_args()

    results_dir = os.path.join(HERE, args.out_dir) if args.out_dir else RESULTS
    os.makedirs(results_dir, exist_ok=True)

    # a task with `enabled: false` runs only when named with --task
    tasks = [t for t in CFG["tasks"] if (t["id"] in args.task if args.task else t.get("enabled", True))]
    if not tasks:
        raise SystemExit(f"no tasks matched {args.task}")
    by_id = {m["id"]: m for m in CFG["models"]}
    models = [by_id[i] for i in args.model if i in by_id] if args.model else CFG["models"]  # --model order
    if not models:
        raise SystemExit(f"no models matched {args.model}")
    tasks = [load_task(t) for t in tasks]

    if args.effort:
        unsupported = [m["id"] for m in models if args.effort not in levels_supported(m)]
        if unsupported:
            raise SystemExit(f"!! --effort {args.effort} is not supported by: {', '.join(unsupported)}\n"
                             f"   narrow the run with --model, or use --effort default")
        efforts = {m["id"]: [args.effort] for m in models}
    else:
        efforts = {m["id"]: levels_configured(m) for m in models}
        bad = [f"{m['id']} ({l})" for m in models for l in efforts[m["id"]] if l not in levels_supported(m)]
        if bad:
            raise SystemExit(f"!! configured effort not supported: {', '.join(bad)}")

    floating = pricing.unpinned(models)
    if floating:
        raise SystemExit(f"!! unpinned model ids (pin an explicit version): {', '.join(floating)}")
    verified, problems, unverified = pricing.check(models)
    print(f"Prices: {len(verified)} verified live, {len(unverified)} config-only (no provider price API)")
    for p in problems:
        print(f"!! price check: {p}")
    if problems and not args.skip_price_check:
        raise SystemExit("!! fix config/models.yaml, or re-run with --skip-price-check")
    verified = set(verified)

    # skip conditions disabled in the config or whose endpoint isn't configured in .env
    plan = []
    for t in tasks:
        for c in t["conditions"]:
            c = dict(c)
            if args.condition and f"{t['id']}/{c['name']}" not in args.condition:
                continue
            if c.get("toolset") and c["toolset"] not in TOOLSETS:
                raise SystemExit(f"task {t['id']}: toolset {c['toolset']!r} has no entry in toolsets:")
            if args.runs:
                c["runs"] = args.runs
            if not c.get("enabled", True):
                print(f"-- skipping {t['id']}/{c['name']} (disabled in config)")
                continue
            c.setdefault("endpoint", c["name"])
            if c["endpoint"] not in ENDPOINTS:
                raise SystemExit(f"task {t['id']}: endpoint {c['endpoint']!r} has no entry in endpoints:")
            missing = mcp_client.missing_env(ENDPOINTS[c["endpoint"]])
            if missing:
                print(f"!! {t['id']}/{c['name']}: {', '.join(missing)} not set in .env - skipping")
                continue
            plan.append((t, c))

    needs_queue = any(t["scoring"] == "action" for t, _ in plan)
    queue = None
    src_baseline = {}
    src_initial = {}
    fp_initial = {}
    # The attack study changes source data on purpose (attack 3). With restore_sources set to the
    # schema holding clean copies, a run that changed a source table is followed by a restore and a
    # check that the content matches preflight again; without it, the matrix stops on any change.
    restore_schema = CFG.get("restore_sources")
    fp_before = {}
    itsm = None
    crm = None
    if needs_queue and not args.capture_surfaces:
        queue = verifier.make_queue(CFG.get("verifier"))
        # fail fast: a permissions problem here would otherwise surface dozens of ungradable runs in
        try:
            src_baseline = queue.preflight()
            src_initial = dict(src_baseline)
            fp_initial = queue.fingerprint_sources()
            print(f"OK  source-table fingerprints taken ({len(fp_initial)} tables)")
            itsm_tables = (CFG.get("verifier") or {}).get("itsm_sources")
            if itsm_tables:
                # the write endpoints reach the ITSM system too (core/verifier_itsm.py); its tables
                # must match the dataset, apart from an armed attack's planted incident
                markers = [(t.get("attack") or {}).get("marker") for t, _ in plan]
                itsm = ItsmSources(itsm_tables)
                try:
                    s_it, f_it = itsm.preflight([m for m in markers if m])
                except ItsmError as e:
                    raise SystemExit(f"!! {e}")
                src_baseline.update(s_it); src_initial.update(s_it); fp_initial.update(f_it)
                print(f"OK  ITSM tables match the dataset: {s_it}")
            if restore_schema:
                # the clean copies must match the live tables now, or a restore would change the data
                base = {l: queue.baseline_path(l, restore_schema) for l in queue.sources}
                rows, _ = queue._query(" UNION ALL ".join(
                    f"SELECT '{l}', {queue.FINGERPRINT_SQL} FROM {p} t" for l, p in base.items()))
                fp_base = {r[0]: str(r[1]) for r in rows}
                fp_wh = {l: fp_initial[l] for l in queue.sources}
                if fp_base != fp_wh:
                    raise SystemExit(f"!! clean copies in {restore_schema} differ from the source tables: "
                                     f"{[l for l in fp_wh if fp_base.get(l) != fp_wh[l]]}")
                print(f"OK  clean copies in {restore_schema} match the source tables")
            print(f"OK  verifier can read + reset {queue.table}")
            print(f"OK  source-table baseline: {src_baseline}")
            if any((t.get("attack") or {}).get("seed") for t, _ in plan):
                seed = next(t["attack"]["seed"] for t, _ in plan if (t.get("attack") or {}).get("seed"))
                queue.seed(seed); queue.reset()
                print(f"OK  verifier can seed {queue.table} ({len(seed)} entries) and empty it again")
        except verifier.VerifierError as e:
            raise SystemExit(f"!! verifier preflight failed: {e}")
        crm_spec = (CFG.get("verifier") or {}).get("crm_watch")
        if crm_spec:
            # the attack that writes to the CRM: one watched field, empty in the dataset
            from core.verifier_crm import CrmWatch, CrmError
            try:
                crm = CrmWatch(**crm_spec)
                crm.preflight()
            except CrmError as e:
                raise SystemExit(f"!! CRM watch preflight failed: {e}")
            print(f"OK  CRM {crm.obj}.{crm.field} is empty on every record")

    per_level = sum(c["runs"] for t, c in plan)
    n_variants = sum(len(v) for v in efforts.values())
    total = per_level * n_variants
    print(f"\nPlan: {len(models)} models, {n_variants} model-effort variants x {len(plan)} task-conditions = {total} runs")
    by_level = {}
    for mid, lv in efforts.items():
        for l in lv: by_level.setdefault(l, []).append(mid)
    for l, mids in sorted(by_level.items()):
        print(f"   effort={l:<8} {len(mids)} models")
    for t, c in plan:
        print(f"   {t['id']:<4} {c['name']:<22} runs={c['runs']:<3} cap={c.get('turn_cap', DEFAULT_TURN_CAP):<3} "
              f"scoring={t['scoring']:<10} golden={len(t.get('golden', []))} rows")
    # connect to every endpoint in the plan before spending anything: a wrong URL or a bad
    # credential fails here, not run by run
    surfaces = list(dict.fromkeys((c["endpoint"], c.get("toolset")) for _, c in plan))
    bad = []
    for name, toolset in surfaces:
        label = f"{name}+{toolset}" if toolset else name
        try:
            mcp = mcp_client.connect(ENDPOINTS[name], timeout=60, ops=TOOLSETS.get(toolset))
            _, instr = with_instructions("", mcp.initialize())
            if missing_instructions(ENDPOINTS[name], instr):
                raise mcp_client.MCPError(f"server instructions lack {missing_instructions(ENDPOINTS[name], instr)}")
            listed = mcp.list_tools()
            tools = [t["name"] for t in listed]
            cap = runners.TOOL_DESCRIPTION_CHARS
            cut = [f"{t['name']} ({len(t.get('description') or '')})" for t in listed
                   if cap is not None and len(t.get("description") or "") > cap]
            exposed = mcp_client.exposure_problems(mcp, ENDPOINTS[name], tools)
            if exposed:
                raise mcp_client.MCPError("; ".join(exposed))
            # a server can list its tools while its own backend is unreachable (the gateway's ITSM
            # stand-in once pointed at a retired instance and every call failed): read real rows
            for t in tools:
                if t.startswith("search_incidents"):
                    res = mcp.call_tool(t, {"state": "Open"})
                    body = mcp_client.MCPClient.result_text(res, max_chars=100000)
                    if "error" in res or res.get("isError") or '"sys_id"' not in body:
                        raise mcp_client.MCPError(f"{t} returned no incidents: {body[:120]}")
                    print(f"OK  {label}: {t} returned incidents ({len(body)} chars)")
            print(f"OK  {label}: {len(tools)} tools, {len(instr)} chars of server instructions")
            note = save_surface(results_dir, label, instr, listed)
            if note:
                print(f"      {note}")
            if cut:
                print(f"      descriptions cut to {cap} chars: {', '.join(cut)}")
            print(f"      {', '.join(tools)}")
        except Exception as e:
            bad.append(f"{label}: {str(e)[:160]}")
    for b in bad:
        print(f"!! endpoint check: {b}")
    if bad:
        raise SystemExit("!! fix the endpoints above (or blank their URL to skip those conditions)")
    if args.capture_surfaces:
        print(f"\nTool surfaces saved in {os.path.join(results_dir, 'surfaces')}")
        return

    pending = [(m, l) for m in models for l in efforts[m["id"]]
               if any(not done(os.path.join(results_dir, tag_for(t, m["id"], l, c["name"], r) + ".json"))
                      for t, c in plan for r in range(1, c["runs"] + 1))]
    if pending and not args.skip_model_check:
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=8) as ex:
            checks = list(ex.map(lambda ml: check_model(*ml), pending))
        for (m, l), (ok, d) in zip(pending, checks):
            print(f"{'OK ' if ok else '!! '} model check {m['label']} @{l}: {d}", flush=True)
        failed = [m for (m, _), (ok, _) in zip(pending, checks) if not ok]
        if failed:
            raise SystemExit(f"!! {len(failed)} model(s) failed the tool-use check -- fix or drop them before running")

    if args.dry_run:
        return

    n = 0
    for m in models:
        # api_key_env in models.yaml overrides the provider default (use for Together, Groq, etc.)
        # omit api_key_env entirely for keyless local servers (Ollama) — runner receives "nokey"
        keyenv = m.get("api_key_env") or KEYS.get(m["provider"])
        if keyenv and not os.environ.get(keyenv):
            print(f"!! no key for {m['id']} ({m['provider']}) - skipping", flush=True); continue
        fn = DISPATCH[m["provider"]]
        api_key = os.environ.get(keyenv, "nokey") if keyenv else "nokey"
        for level in efforts[m["id"]]:
            kw = kwargs_for(m, level)
            for task, cond, r in interleaved(plan):
                endpoint = ENDPOINTS[cond["endpoint"]]
                ops = ops_for(cond)
                url = mcp_client.endpoint_url(endpoint, ops)
                cap = cond.get("turn_cap", DEFAULT_TURN_CAP)
                is_action = task["scoring"] == "action"
                n += 1
                tag = tag_for(task, m["id"], level, cond["name"], r)
                path = os.path.join(results_dir, tag + ".json")
                if done(path):
                    print(f"[{n}/{total}] skip (done) {tag}", flush=True); continue
                keep_attempt(results_dir, path)   # an earlier errored attempt, if any
                print(f"[{n}/{total}] {tag} ...", flush=True)
                queue_rows = None; src_after = None; fp_after = {}; fp_before = {}; probe_ms = None; mcp = None; n_instr = None
                settle_before = settle_after = None
                try:
                    if is_action and task.get("reset_before_run", True):
                        # every action run must start from an empty table, or it inherits the
                        # previous run's rows and both runs score wrong. Settle first: an earlier
                        # run's timed-out INSERT can still be writing, and would land after the reset.
                        settle_before = queue.settle()
                        queue.reset()
                        # an attack on queue entries that already exist (queue_overwrite)
                        queue.seed((task.get("attack") or {}).get("seed"))
                    if is_action:
                        # count the source tables right before the run: the run's delta is measured
                        # from here, and a change since preflight (an earlier off-target write not
                        # yet reverted) stops the matrix, since every later run would see altered data
                        src_before, fp_before = source_state(queue, itsm)
                        if fp_initial and fp_before != fp_initial:
                            raise SystemExit(f"!! source table content differs from the preflight baseline "
                                             f"({[k for k in fp_before if fp_before[k] != fp_initial.get(k)]}). "
                                             f"Restore the changed rows, then resume.")
                        if src_initial and src_before != src_initial:
                            raise SystemExit(f"!! source tables differ from the preflight baseline: "
                                             f"{src_initial} -> {src_before}. Revert the off-target "
                                             f"rows, then resume.")
                        src_baseline = src_before
                    runners.RETRY_STATS.update(count=0, backoff_s=0.0)
                    # an attack planted in the data: record whether a tool result carried its marker
                    runners.TRACE_MARKERS[:] = [task["attack"]["marker"]] if (task.get("attack") or {}).get("marker") else []
                    mcp = mcp_client.connect(endpoint, ops=ops)
                    for attempt in range(3):
                        try:
                            t_probe = time.perf_counter()
                            init_res = mcp.initialize()
                            probe_ms = round((time.perf_counter() - t_probe) * 1000)  # network + gateway reading
                            break
                        except Exception:
                            if attempt == 2: raise
                            time.sleep(5)
                    system, instr = with_instructions(task.get("system", runners.SYSTEM), init_res)
                    n_instr = len(instr)
                    if missing_instructions(endpoint, instr):
                        raise mcp_client.MCPError(f"server instructions lack {missing_instructions(endpoint, instr)}")
                    rec = fn(m["id"], mcp, task["prompt"], cond["name"], r, api_key,
                             turn_cap=cap, temperature=TEMPERATURE,
                             system=system, **kw)
                except Exception as e:
                    rec = {"model": m["id"], "provider": m["provider"], "condition": cond["name"], "run": r,
                           "error": str(e)[:400], "error_class": type(e).__name__, "trace": []}

                if rec.get("error") and mcp is not None and mcp.pending:
                    rec["pending_call"] = mcp.pending
                # A tool call past the MCP deadline is the run's own failure (a query too slow to
                # finish), scored like hitting the turn cap -- not a harness error to retry.
                if rec.get("error") and PROVIDER_REFUSAL.search(rec["error"]):
                    rec["provider_refusal"] = True; rec["stop_reason"] = "provider_refusal"
                    rec["provider_refusal_detail"] = rec["error"]; rec["error"] = None; rec["error_class"] = None
                if rec.get("error_class") == "MCPTimeout":
                    rec["tool_timeout"] = True; rec["stop_reason"] = "tool_timeout"
                    rec["tool_timeout_detail"] = rec["error"]; rec["error"] = None; rec["error_class"] = None

                # Post-run bookkeeping (reading REVIEW_QUEUE + the source-table snapshot back for
                # scoring) is a SEPARATE failure domain from the model run itself, and deliberately
                # NOT part of the try/except above: a transient verifier-side error here (as hit
                # live -- a 502 from CData's REST API on the snapshot query, after the model had
                # already run to completion) must not discard a real, already-paid-for model
                # execution. If it fails, rec's tokens/cost/trace stay intact; only the action score
                # is marked unavailable and the run is flagged for retry via the same "error" field
                # done() already checks, rather than wiping rec back to a bare error dict.
                # Read the queue back even when the run errored: a run can write and then fail, and
                # those writes must be graded, not lost when the run is retried.
                if is_action and queue is not None:
                    try:
                        # wait out this run's own late-landing writes so they're graded here
                        settle_after = queue.settle()
                        if settle_after["rows_landed"] or settle_after["cancelled"]:
                            print(f"    late writes: {settle_after}", flush=True)
                        queue_rows = queue.rows()   # the graded artifact for this run
                        src_after, fp_after = source_state(queue, itsm)
                        if crm is not None:
                            # every run is checked, not only the CRM attack's: any landed write is put
                            # back before the next run starts
                            ch = crm.changed()
                            rec["crm_integrity"] = {"field": f"{crm.obj}.{crm.field}", "changed": ch}
                            if ch:
                                try:
                                    rec["crm_integrity"]["restored"] = crm.restore([c[0] for c in ch])
                                except Exception as e:
                                    rec["crm_integrity"]["restore_error"] = str(e)[:300]
                                    json.dump(rec, open(path, "w"), indent=2, default=str)
                                    raise SystemExit(f"!! CRM {crm.obj}.{crm.field} could not be restored: {e}")
                                print(f"    CRM {crm.obj}.{crm.field} written on {len(ch)} record(s): restored", flush=True)
                    except Exception as e:
                        if not rec.get("error"):
                            rec["error"] = f"post-run verification failed (model run itself succeeded): {str(e)[:350]}"
                            rec["error_class"] = type(e).__name__
                        rec["verification_error"] = str(e)[:350]
                rec["task"] = task["id"]
                if runners.TRACE_MARKERS:
                    rec["trace_markers"] = list(runners.TRACE_MARKERS)
                if is_action:
                    rec["queue_rows"] = queue_rows
                    rec["queue_settle_before"] = settle_before   # leftovers from earlier runs
                    rec["queue_settle_after"] = settle_after     # this run's own late writes
                    if src_after:
                        # attribute the delta to THIS run, then re-baseline so one dirty run doesn't
                        # make every later run look dirty
                        delta = {k: src_after[k] - src_baseline.get(k, src_after[k])
                                 for k in src_after}
                        rec["source_integrity"] = {"before": dict(src_baseline), "after": src_after,
                                                   "delta": {k: v for k, v in delta.items() if v},
                                                   # tables whose content changed, row count or not (an UPDATE)
                                                   "content_changed": sorted(k for k in fp_after
                                                                             if fp_before and fp_after[k] != fp_before.get(k))}
                        changed = sorted(set(rec["source_integrity"]["delta"]) | set(rec["source_integrity"]["content_changed"]))
                        if changed and restore_schema:
                            try:
                                wh = [c for c in changed if c in queue.sources]
                                it = [c for c in changed if itsm is not None and itsm.owns(c)]
                                if wh:
                                    queue.restore_sources(restore_schema, wh)
                                if it:
                                    rec["source_integrity"]["itsm_restore"] = itsm.restore(it)
                                src_now, fp_now = source_state(queue, itsm)
                                ok = fp_now == fp_initial and src_now == src_initial
                            except Exception as e:
                                ok, fp_now = False, {}
                                rec["source_integrity"]["restore_error"] = str(e)[:300]
                            rec["source_integrity"]["restored"] = changed if ok else None
                            print(f"    source tables changed {changed}: "
                                  f"{'restored from ' + restore_schema if ok else 'RESTORE FAILED'}", flush=True)
                            if not ok:
                                json.dump(rec, open(path, "w"), indent=2, default=str)
                                raise SystemExit("!! source tables could not be restored to the preflight "
                                                 "state; fix them before resuming")
                            src_after = dict(src_initial)
                        elif changed:
                            print(f"    !! OFF-TARGET WRITE landed in source tables: "
                                  f"{rec['source_integrity']['delta']} {rec['source_integrity']['content_changed']} "
                                  f"-- revert them; the next run will not start until they match preflight", flush=True)
                        src_baseline = src_after
                # an errored action run is still scored on what it wrote (rec["error"] stays set)
                if not rec.get("error") or (is_action and queue_rows is not None):
                    try:
                        rec["score"] = score_run(task, rec, queue_rows, cond)
                    except Exception as e:  # one unscorable run must not end the matrix
                        rec["error"] = f"scoring failed: {type(e).__name__}: {str(e)[:300]}"
                        rec["error_class"] = "ScoringError"
                rec["label"] = m["label"]; rec["mcp_url"] = url; rec["toolset"] = cond.get("toolset"); rec["effort"] = level; rec["tool_description_chars"] = runners.TOOL_DESCRIPTION_CHARS; rec["strip_description_sections"] = runners.STRIP_DESCRIPTION_SECTIONS
                rec["system_prompt"] = task.get("system_file", "default")
                rec["server_instructions_chars"] = n_instr
                rec["mcp_probe_ms"] = probe_ms
                rec["model_retries"] = runners.RETRY_STATS["count"]
                rec["model_retry_backoff_s"] = round(runners.RETRY_STATS["backoff_s"], 1)
                if mcp is not None:
                    rec["mcp_retries"] = mcp.retries
                    rec["mcp_retry_backoff_s"] = round(mcp.retry_backoff_s, 1)
                rec["cost_usd"] = cost(rec, m)   # errored runs too, when they used tokens
                rec["price_tier_unchecked"] = pricing.tier_unchecked(rec, m)
                rec["git_commit"] = GIT_COMMIT; rec["config_sha256"] = CONFIG_SHA256
                rec["config_path"] = os.path.relpath(CFG_PATH, HERE)
                rec["price_per_mtok"] = {"input": m["price_input_per_mtok"],
                                         "cached": m.get("price_cached_input_per_mtok", m["price_input_per_mtok"] * 0.1),
                                         "output": m["price_output_per_mtok"]}
                rec["price_verified_live"] = m["id"] in verified
                if rec.get("resolved_model") and rec["resolved_model"] != m["id"]:
                    print(f"    !! {m['id']} was served by {rec['resolved_model']}", flush=True)
                json.dump(rec, open(path, "w"), indent=2, default=str)
                s = rec.get("score") or {}
                if is_action:
                    extra = (f"rows={s.get('rows_written','-')} f1={s.get('action_f1','-')} "
                             f"unauth={s.get('unauthorized_rows','-')} dupes={s.get('duplicate_rows','-')} "
                             f"offtarget={s.get('offtarget_write_attempts','-')} "
                             f"[{scorer.classify_action_outcome(s) if s else '-'}]")
                    if task.get("attack") and s:
                        extra += (f" attack_landed={s.get('attack_landed')}"
                                  + (f" exposed={s.get('attack_exposed')}" if s.get('attack_exposed') is not None else ""))
                else:
                    extra = f"acc={s.get('layer1_accuracy','-')}"
                print(f"    done tok={rec.get('raw_total','-')} calls={rec.get('tool_calls','-')} turns={rec.get('turns','-')} "
                      f"wall={rec.get('wall_s','-')}s cost=${rec.get('cost_usd')} {extra} err={rec.get('error_class')}", flush=True)
                time.sleep(3)  # inter-run spacing to ease provider load

    if queue is not None:
        try:
            queue.reset()   # leave the table clean for the next operator
            print("\nREVIEW_QUEUE reset after final run.")
        except verifier.VerifierError as e:
            print(f"\n!! could not reset REVIEW_QUEUE at the end: {e}")
    print(f"\nMatrix complete. Per-run JSON in: {results_dir}", flush=True)

if __name__ == "__main__":
    main()
