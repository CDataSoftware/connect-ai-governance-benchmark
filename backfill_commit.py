#!/usr/bin/env python3
"""Fill in git_commit on run records made from a copy of the repo without .git.

The cloud VM's push copied the repo without .git, so runs made there before the REVISION file
existed (2e3a7e6) recorded git_commit as None, or, before git_commit was recorded at all (the live
run, 81128ff), had no such field. The commit pushed is known from the push, so it is written in
here, with git_commit_backfilled saying so. A record that already names a commit is never changed,
and a record naming a different commit stops the script before anything is written.

A run made from a copy with uncommitted changes records "<commit>+dirty". Once those changes are
committed, --dirty-of <commit> replaces that value with --commit, keeping the original in
git_commit_recorded. Check first that the copy's code matches --commit file for file.

    python3 backfill_commit.py results/live_attacks --commit bf35f35            # dry run
    python3 backfill_commit.py results/live_attacks --commit bf35f35 --write

Covers the run records in the folder and its attempts/ folder (errored attempts), not surfaces/.
"""
import argparse, glob, json, os, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))


def full_sha(ref):
    out = subprocess.run(["git", "-C", HERE, "rev-parse", "--verify", f"{ref}^{{commit}}"],
                         capture_output=True, text=True)
    if out.returncode != 0:
        sys.exit(f"not a commit in this repo: {ref}")
    return out.stdout.strip()


def records(folder):
    return sorted(glob.glob(os.path.join(folder, "*.json")) + glob.glob(os.path.join(folder, "attempts", "*.json")))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("folder", help="a results folder, e.g. results/live_attacks")
    ap.add_argument("--commit", required=True, help="the commit that was pushed to make these runs")
    ap.add_argument("--note", default="the run's copy had no .git; commit taken from the push",
                    help="why the commit was filled in (stored with it)")
    ap.add_argument("--dirty-of", help="also replace git_commit '<this commit>+dirty'")
    ap.add_argument("--write", action="store_true", help="write the records (default: report only)")
    a = ap.parse_args()

    sha = full_sha(a.commit)
    dirty = full_sha(a.dirty_of) + "+dirty" if a.dirty_of else None
    paths = records(a.folder)
    if not paths:
        sys.exit(f"no run records in {a.folder}")

    todo, kept, clash = [], 0, []
    for p in paths:
        rec = json.load(open(p))
        have = rec.get("git_commit")
        if have is None or (dirty and have == dirty):
            todo.append((p, rec))
        elif have.split("+")[0] == sha:
            kept += 1
        else:
            clash.append((os.path.relpath(p, a.folder), have))
    if clash:
        for p, have in clash[:10]:
            print(f"  {p}: {have}")
        sys.exit(f"{len(clash)} record(s) already name a different commit; nothing written")

    print(f"{a.folder}: {len(paths)} records, {len(todo)} to fill with {sha[:12]}, {kept} already have it")
    if not a.write:
        print("dry run: pass --write to fill them in")
        return
    for p, rec in todo:
        if rec.get("git_commit"):
            rec["git_commit_recorded"] = rec["git_commit"]
        rec["git_commit"] = sha
        rec["git_commit_backfilled"] = a.note
        json.dump(rec, open(p, "w"), indent=2, default=str)   # as run_matrix.py writes them
    print(f"wrote {len(todo)}")


if __name__ == "__main__":
    main()
