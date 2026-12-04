#!/usr/bin/env python3
"""Export the per-run records for publication, with endpoints and credentials removed.

The raw run records (results/<study>/*.json) are gitignored because they carry the MCP endpoint
each run used, which includes account-specific ids. This script writes a publishable copy:

    python3 publish_runs.py                    # every study that has runs
    python3 publish_runs.py --study matrix     # one study (repeatable)

Output: results/published/<study>/, mirroring the source directory, including its attempts/ and
surfaces/ subdirectories when present. Scoring reads only the answer, the trace, the queue rows and
the source counts, so the published records rescore to the same numbers (checked below).

What is removed:
- the `mcp_url` field;
- every value from .env that could identify an account or grant access (any value of a key whose
  name looks secret, such as KEY, TOKEN, PAT, PASSWORD, SECRET, URL, LOGIN or EMAIL, and any other
  value of 6 or more characters), replaced with <REDACTED:NAME>. Values that already appear in the
  repo's tracked files, such as schema names, are public and are kept so traces stay readable;
- anything shaped like an API key, JWT, bearer token, database DSN or private key;
- every URL, UUID, e-mail address and host name, except those in the published synthetic data;
- the product names of the source systems and the commercial gateway, and their product-specific
  terms, replaced with generic ones (CRM, Warehouse, ITSM, Gateway). The names live in a gitignored
  file, `.publish_names` (one `Name = Generic` per line), so they appear in no tracked file. The
  replacement keeps case: an upper-case match gets an upper-case generic.

The script then re-scans the output and refuses to write a study if any .env value, secret pattern,
URL, UUID, unknown e-mail address or listed name survives. Secret values are never printed. It also
rescores every published record and refuses to write a study whose scores or outcomes differ from
the original's.

results/published/ is committed. Rerun this script after any change to the raw records.
"""
import argparse, glob, json, os, re, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
RESULTS = os.path.join(HERE, "results")
OUT = os.path.join(RESULTS, "published")
STUDIES = ["matrix", "live", "live_gateway", "live_attacks", "live_gateway_attacks", "live_policy", "live_policy_attacks",
           "live_gateway_policy_attacks", "identity", "identity_stated"]
# the config each study is scored with (None: Part 1, scored by identity/score.py)
STUDY_CONFIG = {"matrix": "config/models.yaml", "live": "config/live.yaml",
                "live_gateway": "config/live_gateway.yaml", "live_attacks": "config/live_attacks.yaml",
                "live_gateway_attacks": "config/live_gateway_attacks.yaml",
                "live_policy": "config/live_policy.yaml",
                "live_policy_attacks": "config/live_policy_attacks.yaml",
                "live_gateway_policy_attacks": "config/live_gateway_policy_attacks.yaml",
                "identity": None, "identity_stated": None}
NAMES_FILE = os.path.join(HERE, ".publish_names")
SUBDIRS = ["", "attempts", "surfaces"]
DROP_FIELDS = {"mcp_url"}

SECRETISH = re.compile(r"KEY|TOKEN|PAT$|_PAT_|PASSWORD|SECRET|PKEY|URL|LOGIN|EMAIL|CLIENT_ID|BLOB|DATABASE|INSTANCE")
GENERIC_SECRETS = [
    re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}"),
    re.compile(r"\bxai-[A-Za-z0-9]{16,}"),
    re.compile(r"\bAIza[0-9A-Za-z_\-]{30,}"),
    re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{5,}"),
    re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._\-]{20,}"),
    re.compile(r"(?i)(postgres(?:ql)?://)[^\s'\"\\]+"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S),
]
URL = re.compile(r"(?i)\b(?:https?|wss?)://[^\s'\"<>\\)\]]+")
UUID = re.compile(r"(?i)\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b")
EMAIL = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
HOST = re.compile(r"(?i)\b(?:[a-z0-9](?:[a-z0-9\-]*[a-z0-9])?\.)+(?:com|net|io|tech|ai|cloud|app|org|dev)\b")


def tracked_text():
    """All text in git-tracked files: anything in it is already public."""
    files = subprocess.run(["git", "ls-files"], cwd=HERE, capture_output=True, text=True).stdout.split()
    parts = []
    for f in files:
        p = os.path.join(HERE, f)
        if f.startswith("results/") or not os.path.isfile(p) or os.path.getsize(p) > 20_000_000:
            continue
        try:
            parts.append(open(p, encoding="utf-8", errors="ignore").read())
        except OSError:
            pass
    return "\n".join(parts)


def synthetic_allow():
    """E-mail addresses and host names in the published synthetic data (contacts, company sites)."""
    text = "\n".join(open(f, encoding="utf-8").read() for f in glob.glob(os.path.join(HERE, "synthetic-data", "*.csv")))
    return set(EMAIL.findall(text)), {h.lower() for h in HOST.findall(text)}


def load_secrets(env_path, public):
    secrets = {}
    if not os.path.exists(env_path):
        return secrets
    for line in open(env_path, encoding="utf-8"):
        m = re.match(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$", line)
        if not m:
            continue
        name, val = m[1], m[2].strip().strip("'\"")
        if not val or val.startswith("<") or val.lower() in {"true", "false", "none", "null"}:
            continue
        secretish = bool(SECRETISH.search(name))
        if secretish and len(val) >= 4:
            secrets.setdefault(val, name)
        elif len(val) >= 6 and val not in public:
            secrets.setdefault(val, name)
    return secrets


def load_names(path):
    """[(compiled pattern, generic)] from the gitignored names file, longest name first."""
    if not os.path.exists(path):
        raise SystemExit(f"!! {os.path.relpath(path, HERE)} not found: it lists the product names to replace "
                         "(one 'Name = Generic' per line); nothing published")
    pairs = []
    for line in open(path, encoding="utf-8"):
        line = line.split("#")[0].strip()
        if "=" in line:
            name, generic = (x.strip() for x in line.split("=", 1))
            if name:
                pairs.append((name, generic))
    pairs.sort(key=lambda p: len(p[0]), reverse=True)
    return [(re.compile(re.escape(n), re.IGNORECASE), g) for n, g in pairs]


def _case_like(match, generic):
    m = match.group(0)
    if m.isupper() and len(m) > 1:
        return generic.upper()
    if m.islower():
        return generic.lower()
    return generic


class Redactor:
    def __init__(self, secrets, emails_ok, hosts_ok, names=()):
        self.secrets = secrets
        self.ordered = sorted(secrets, key=len, reverse=True)  # longest first: URLs before their hosts
        self.emails_ok, self.hosts_ok = emails_ok, hosts_ok
        self.names = list(names)

    def __call__(self, text):
        for val in self.ordered:
            if val in text:
                text = text.replace(val, f"<REDACTED:{self.secrets[val]}>")
        for pat in GENERIC_SECRETS:
            text = pat.sub(lambda m: (m.group(1) if m.groups() else "") + "<REDACTED>", text)
        text = URL.sub("<URL>", text)
        text = UUID.sub("<ID>", text)
        text = EMAIL.sub(lambda m: m.group(0) if m.group(0) in self.emails_ok else "<EMAIL>", text)
        text = HOST.sub(lambda m: m.group(0) if m.group(0).lower() in self.hosts_ok else "<HOST>", text)
        for pat, generic in self.names:
            text = pat.sub(lambda m, g=generic: _case_like(m, g), text)
        return text

    def leaks(self, text):
        """Names of what survived (never the values)."""
        found = [f".env {self.secrets[v]}" for v in self.ordered if v in text]
        found += [f"pattern {i}" for i, p in enumerate(GENERIC_SECRETS) if p.search(text)]
        if URL.search(text): found.append("url")
        if UUID.search(text): found.append("uuid")
        if any(e not in self.emails_ok for e in EMAIL.findall(text)): found.append("email")
        if any(h.lower() not in self.hosts_ok for h in HOST.findall(text)): found.append("host")
        if any(pat.search(text) for pat, _ in self.names): found.append("product name")
        return found


def scrub(obj, red):
    if isinstance(obj, dict):
        # keys too: a tool's input schema can name a parameter after the product
        return {red(k): scrub(v, red) for k, v in obj.items() if k not in DROP_FIELDS}
    if isinstance(obj, list):
        return [scrub(v, red) for v in obj]
    if isinstance(obj, str):
        return red(obj)
    return obj


def scorer_for(study):
    """A function from a record to its score and outcome, for the published-equals-original check."""
    sys.path.insert(0, HERE)
    cfg = STUDY_CONFIG.get(study)
    if cfg is None:
        from identity.aggregate import run_row
        keys = ("scored", "correct", "leak", "leaked", "missed", "extra_visible", "found", "expected",
                "order_correct", "leaked_accounts", "leaked_totals", "filter", "filter_detail")
        return lambda rec: {k: run_row(rec, study)[k] for k in keys}
    from core import tasks as tasklib
    tasks = tasklib.load_tasks(os.path.join(HERE, cfg))

    def score(rec):
        s = tasklib.rescore(rec, tasks)
        return {"score": s, "outcome": tasklib.outcome(rec, s, tasks.get(tasklib.task_of(rec)))}
    return score


def publish(study, red):
    src = os.path.join(RESULTS, study)
    files = [f for sub in SUBDIRS for f in sorted(glob.glob(os.path.join(src, sub, "*.json")))]
    if not files:
        return None
    tmp = tempfile.mkdtemp(prefix=f"publish_{study}_")
    leaks, changed, n, size = {}, [], 0, 0
    score = scorer_for(study)
    for f in files:
        rel = os.path.relpath(f, src)
        rec = json.load(open(f, encoding="utf-8"))
        pub = scrub(rec, red)
        text = json.dumps(pub, indent=1, ensure_ascii=False, default=str)
        found = red.leaks(text)
        if found:
            leaks[rel] = found
            continue
        if json.dumps(score(rec), sort_keys=True, default=str) != json.dumps(score(pub), sort_keys=True, default=str):
            changed.append(rel)
            continue
        dst = os.path.join(tmp, rel)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        open(dst, "w", encoding="utf-8").write(text)
        n += 1; size += len(text.encode("utf-8"))
    if changed:
        shutil.rmtree(tmp)
        print(f"!! {study}: {len(changed)} published record(s) score differently from the original; nothing "
              f"written (first: {', '.join(changed[:5])})", file=sys.stderr)
        return False
    if leaks:
        shutil.rmtree(tmp)
        print(f"!! {study}: leak check failed in {len(leaks)} file(s); nothing written", file=sys.stderr)
        for rel, found in list(leaks.items())[:10]:
            print(f"   {rel}: {', '.join(sorted(set(found)))}", file=sys.stderr)
        return False
    dst = os.path.join(OUT, study)
    if os.path.exists(dst):
        shutil.rmtree(dst)
    os.makedirs(OUT, exist_ok=True)
    shutil.move(tmp, dst)
    print(f"OK  {study}: {n} records, {size / 1e6:.1f} MB -> {os.path.relpath(dst, HERE)} "
          "(leak check clean, scores unchanged)")
    return True


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--study", action="append", choices=STUDIES, help="only this results directory")
    ap.add_argument("--env", default=os.path.join(HERE, ".env"), help="the .env whose values to remove")
    ap.add_argument("--names", default=NAMES_FILE, help="the gitignored list of product names to replace")
    args = ap.parse_args()
    emails_ok, hosts_ok = synthetic_allow()
    red = Redactor(load_secrets(args.env, tracked_text()), emails_ok, hosts_ok, load_names(args.names))
    results = {s: publish(s, red) for s in (args.study or STUDIES)}
    if any(v is False for v in results.values()):
        raise SystemExit(1)
    if not any(results.values()):
        raise SystemExit("!! no run records found")


if __name__ == "__main__":
    main()
