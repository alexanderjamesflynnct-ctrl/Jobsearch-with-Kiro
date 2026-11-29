#!/usr/bin/env python3
r"""Build a clean, history-free copy of the allow-listed source for a PUBLIC repository.

Nothing is changed in your repo. The copy goes to a NEW folder (never overwrites or deletes)
and is committed as a fresh one-commit git repo you can inspect before pushing.

  python tools/export_public.py                      -> <repo>/_public_export_<timestamp>
  python tools/export_public.py --out D:\temp\public --deny-term "my phone" --deny-term "my@email"

Steps: pick allow-listed files -> scan them for secrets (stops before copying if anything
looks like one) -> copy -> add a clean .gitignore -> git init + one commit.
Matches are reported as file:line:rule only, never the matched text.
"""
import argparse
import datetime
import re
import subprocess
import sys
from pathlib import Path

ALLOW = [
    r"^(README|ARCHITECTURE|API|DEVELOPMENT|SETUP)\.md$",
    r"^webapp/client/", r"^webapp/api_cs/", r"^launcher/", r"^browser-extension/",
    r"^SearchCode/(db|migrate_db|linkedin_import|linkedin_jobs|indeed_jobs|adzuna_jobs|scan_code_stats|create_empty_jobs_db)\.py$",
    r"^SearchCode/(schema\.sql|countries\.json|\.env\.example)$",
    r"^SearchCode/migrations/.*\.sql$",
]
DENY = [
    r"(^|/)(bin|obj|node_modules|__pycache__|backups|dist|build)/",
    r"\.(exe|dll|pdb|pdf|pyc|db|sqlite3?|log)$",
    r"(^|/)\.env$", r"(^|/)[^/]*\.pat\.json$", r"(^|/)repo-config\.json$",
    r"(^|/)kuraiaepiai\.config\.json$",
]
SECRET_RULES = [
    ("AWS access key id", r"\b(AKIA|ASIA)[0-9A-Z]{16}\b"),
    ("private key block", r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    ("secret-like assignment", r"(?i)\b(secret|token|passw(or)?d|pat|api[_-]?key|access[_-]?key)\b[\"']?\s*[:=]\s*[\"']?[A-Za-z0-9/+_\-=]{24,}"),
    ("password in connection string", r"(?i)\b(password|pwd)\s*=\s*[^;\s\"']{6,}"),
    ("long token-like string", r"\b[A-Za-z0-9]{52,}\b"),
    ("12-digit number (possible AWS account id)", r"(?<![0-9])[0-9]{12}(?![0-9])"),
]
LOCKFILES = ("package-lock.json",)
PUBLIC_GITIGNORE = "jobs.db\n*.db\n*.sqlite3\n.env\nbin/\nobj/\nnode_modules/\nbackups/\n__pycache__/\n*.pat.json\n"


def git(repo, *args, trust=False, check=True):
    cmd = ["git"] + (["-c", "safe.directory=*"] if trust else []) + ["-C", str(repo)] + list(args)
    r = subprocess.run(cmd, capture_output=True, text=True)
    if check and r.returncode:
        raise RuntimeError(f"git {' '.join(args)} failed: {r.stderr.strip()[:300]}")
    return r.stdout


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--repo", help="source repo (default: the repo this script lives in)")
    ap.add_argument("--out", help="NEW output folder (must not exist)")
    ap.add_argument("--deny-term", action="append", default=[], help="text that must not appear anywhere (repeatable)")
    ap.add_argument("--no-git", action="store_true", help="copy files only; skip git init/commit")
    ap.add_argument("--trust-directory", action="store_true", help="add safe.directory=* (sandbox tests only)")
    a = ap.parse_args()

    repo = Path(a.repo).resolve() if a.repo else Path(__file__).resolve().parent.parent
    ts = datetime.datetime.now().strftime("%Y%m%d_%H%M")
    out = Path(a.out).resolve() if a.out else repo / f"_public_export_{ts}"
    if out.exists():
        print(f"REFUSING: {out} already exists. Choose a new --out; this script never overwrites or deletes."); return 2

    listing = git(repo, "ls-files", "-z", "--cached", "--others", "--exclude-standard", trust=a.trust_directory)
    allow = [re.compile(p) for p in ALLOW]; deny = [re.compile(p, re.I) for p in DENY]
    chosen, skipped = [], 0
    for rel in sorted(set(x for x in listing.split("\0") if x)):
        p = repo / rel
        if not p.is_file():
            continue
        if any(r.search(rel) for r in allow) and not any(r.search(rel) for r in deny):
            if p.stat().st_size > 5_000_000:
                print(f"SKIPPING (over 5 MB): {rel}"); skipped += 1; continue
            chosen.append(rel)
        else:
            skipped += 1

    rules = [(n, re.compile(p)) for n, p in SECRET_RULES]
    terms = [t.lower() for t in a.deny_term]
    hits = []
    for rel in chosen:
        data = (repo / rel).read_bytes()
        if b"\0" in data:
            continue
        text = data.decode("utf-8", "ignore")
        for i, line in enumerate(text.splitlines(), 1):
            for name, rx in rules:
                if name == "long token-like string" and rel.endswith(LOCKFILES):
                    continue
                if rx.search(line):
                    hits.append((rel, i, name))
            for n, t in enumerate(terms, 1):
                if t in line.lower():
                    hits.append((rel, i, f"deny term #{n}"))
    if hits:
        print(f"STOPPED: {len(hits)} possible secret/private-data hit(s). Nothing was copied.\n(file:line:rule, matched text deliberately not shown)")
        for rel, i, name in hits[:60]:
            print(f"   {rel}:{i}: {name}")
        if len(hits) > 60:
            print(f"   ... and {len(hits) - 60} more")
        print("Review each one: fix the file, or if it is a false positive tell me and I will adjust the rule."); return 3

    for rel in chosen:
        dest = out / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes((repo / rel).read_bytes())
    (out / ".gitignore").write_text(PUBLIC_GITIGNORE, encoding="utf-8")

    areas = {}
    for rel in chosen:
        k = "/".join(rel.split("/")[:2]) if "/" in rel else "(root)"
        areas[k] = areas.get(k, 0) + 1
    print(f"Exported {len(chosen)} files to {out}  ({skipped} files left out)")
    for k, n in sorted(areas.items()):
        print(f"   {n:4d}  {k}")
    if not a.no_git:
        git(out, "init", "-q", "-b", "main")
        git(out, "add", "-A")
        git(out, "commit", "-q", "-m", "Initial public release")
        print("Created a fresh git repo with one commit (no history from the private repo).")
    print("\nNot built or compiled. Review the folder, then push it with tools/push_with_token.py --repo-dir <this folder>.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
