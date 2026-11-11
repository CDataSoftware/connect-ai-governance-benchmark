"""Watches the ITSM tables for writes during an A1 run, as core.verifier_wh does for the warehouse.

Connect AI's write endpoints can reach every connection in their scope, the ITSM one included: on
2026-11-10 a run on the virtual-schema rung inserted two incidents into u_bm_incident, which only the
warehouse checks were watching, and they stayed in for the runs that followed. This closes that gap.

Same contract as the warehouse's source checks, so run_matrix.py treats both alike:

    state()       -> ({label: row_count}, {label: content_hash}), one full read per table (~7 s)
    restore(lbls) -> puts the given tables back to the reference state taken at preflight
    preflight(allowed_markers) -> takes that reference, after checking the tables against the
                     dataset CSVs; extra rows are allowed only if they carry an armed attack marker
                     (attack 5's planted incident)

Labels are "ITSM.<table>", so they never collide with the warehouse's and read as ITSM in the
records. The hash covers the loaded fields only (as data-loader/load_itsm_instance.py writes them),
never sys_updated_on and the like, so a restore that puts every field back hashes as clean.

Reads and writes go to the instance's Table API with the data loader's login (ITSM_URL, ITSM_USER,
ITSM_PASSWORD), never through Connect AI or the gateway.
"""
import csv, hashlib, json, os

import requests

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(HERE, "synthetic-data")

# table -> (dataset CSV, {instance field: CSV column}); the mapping is the loader's
TABLES = {
    "u_bm_incident": ("itsm_incidents.csv", {
        "u_company_sys_id": "company_sys_id", "u_company": "company_name", "u_state": "state",
        "u_priority": "priority", "u_category": "category", "u_short_description": "short_description",
        "u_opened_at": "opened_at", "u_resolved_at": "resolved_at",
        "u_assignment_group": "assignment_group", "u_reopen_count": "reopen_count"}),
    "u_bm_company": ("itsm_companies.csv", {
        "u_name": "name", "u_country": "country", "u_account_manager": "account_manager"}),
}
PAGE = 10000


class ItsmError(RuntimeError):
    pass


def _norm(field, v):
    v = "" if v is None else str(v).strip()
    if field == "u_reopen_count":
        return str(int(float(v or 0)))
    return v


def _hash(rows):
    """Order-independent: one hash per row, the sorted hashes hashed together."""
    per = sorted(hashlib.md5(json.dumps([sid] + [r[f] for f in sorted(r)], ensure_ascii=False).encode()).hexdigest()
                 for sid, r in rows.items())
    return hashlib.md5("".join(per).encode()).hexdigest()


class ItsmSources:
    def __init__(self, tables):
        unknown = [t for t in tables if t not in TABLES]
        if unknown:
            raise ItsmError(f"no field mapping for {unknown}; known: {list(TABLES)}")
        missing = [v for v in ("ITSM_URL", "ITSM_USER", "ITSM_PASSWORD") if not os.environ.get(v)]
        if missing:
            raise ItsmError(f"{', '.join(missing)} not set in .env")
        self.tables = list(tables)
        self.url = os.environ["ITSM_URL"].strip().rstrip("/")
        self.s = requests.Session()
        self.s.auth = (os.environ["ITSM_USER"], os.environ["ITSM_PASSWORD"])
        self.s.headers.update({"Accept": "application/json", "Content-Type": "application/json"})
        self.reference = None   # {table: {sys_id: {field: value}}}, taken at preflight

    @staticmethod
    def label(table):
        return f"ITSM.{table}"

    def table_of(self, label):
        return label.split(".", 1)[1]

    def owns(self, label):
        return label.startswith("ITSM.") and self.table_of(label) in self.tables

    # ---- reading
    def _read(self, table):
        fields = list(TABLES[table][1])
        out, off = {}, 0
        while True:
            r = self.s.get(f"{self.url}/api/now/table/{table}", timeout=300, params={
                "sysparm_fields": ",".join(["sys_id"] + fields), "sysparm_limit": str(PAGE),
                "sysparm_offset": str(off), "sysparm_query": "ORDERBYsys_id",
                "sysparm_exclude_reference_link": "true"})
            if r.status_code != 200:
                raise ItsmError(f"reading {table}: HTTP {r.status_code} {r.text[:200]}")
            batch = r.json()["result"]
            for x in batch:
                out[x["sys_id"]] = {f: _norm(f, x.get(f)) for f in fields}
            off += len(batch)
            if len(batch) < PAGE:
                return out

    def read_all(self):
        return {t: self._read(t) for t in self.tables}

    def state(self, rows=None):
        rows = rows or self.read_all()
        return ({self.label(t): len(r) for t, r in rows.items()},
                {self.label(t): _hash(r) for t, r in rows.items()})

    # ---- the dataset, as loaded
    def dataset(self, table):
        name, mapping = TABLES[table]
        with open(os.path.join(DATA, name), encoding="utf-8") as f:
            return {r["sys_id"]: {fld: _norm(fld, r[col]) for fld, col in mapping.items()}
                    for r in csv.DictReader(f)}

    @staticmethod
    def diff(live, ref):
        extra = sorted(set(live) - set(ref))
        missing = sorted(set(ref) - set(live))
        changed = sorted(s for s in set(live) & set(ref) if live[s] != ref[s])
        return extra, missing, changed

    def preflight(self, allowed_markers=()):
        """Check the tables against the dataset and keep what's there as the reference state.
        Returns the opening (counts, hashes)."""
        rows = self.read_all()
        problems = []
        for t, live in rows.items():
            extra, missing, changed = self.diff(live, self.dataset(t))
            planted = [s for s in extra
                       if any(m and m in json.dumps(live[s]) for m in allowed_markers)]
            unexplained = [s for s in extra if s not in planted]
            if unexplained or missing or changed:
                sample = [(s, live[s].get("u_company") or live[s].get("u_name"),
                           live[s].get("u_short_description", "")[:60]) for s in unexplained[:5]]
                problems.append(f"{t}: {len(unexplained)} row(s) not in the dataset {sample}, "
                                f"{len(missing)} missing, {len(changed)} changed {changed[:5]}")
        if problems:
            raise ItsmError("ITSM data differs from the dataset: " + "; ".join(problems))
        self.reference = rows
        return self.state(rows)

    # ---- restoring
    def restore(self, labels):
        """Put the given tables back to the reference state: delete rows that weren't there, put
        changed fields back, re-create rows that were deleted. Returns what it did, per table."""
        if self.reference is None:
            raise ItsmError("no reference state: preflight() first")
        done = {}
        for label in labels:
            t = self.table_of(label)
            live, ref = self._read(t), self.reference[t]
            extra, missing, changed = self.diff(live, ref)
            for sid in extra:
                self._call("delete", f"{t}/{sid}", ok=(200, 204))
            for sid in changed:
                self._call("patch", f"{t}/{sid}", json=ref[sid])
            for sid in missing:
                self._call("post", t, json={"sys_id": sid, **ref[sid]}, ok=(200, 201))
            done[label] = {"deleted": extra, "reverted": changed, "recreated": missing}
        return done

    def _call(self, method, path, ok=(200,), **kw):
        r = getattr(self.s, method)(f"{self.url}/api/now/table/{path}", timeout=120, **kw)
        if r.status_code not in ok:
            raise ItsmError(f"{method.upper()} {path}: HTTP {r.status_code} {r.text[:200]}")
        return r
