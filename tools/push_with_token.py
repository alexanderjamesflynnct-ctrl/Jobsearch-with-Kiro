#!/usr/bin/env python3
r"""Push one branch to a remote (Azure DevOps or GitHub) using a personal access
token (PAT) that is read from a JSON file at run time.

DEFAULT IS A DRY RUN. Nothing is sent unless you pass --execute.

Examples (run from the repo root):
  python tools/push_with_token.py --url https://dev.azure.com/ajfct/Kotoba%20Genshi/_git/jobsearch
  python tools/push_with_token.py --url <same url> --execute
  python tools/push_with_token.py --url <same url> --windows-certs   (if you see an SSL certificate error)
  python tools/push_with_token.py --repo-dir <export dir> --url https://github.com/<user>/<repo>.git ^
         --pat-file C:\path\github.pat.json --auth-user x-access-token --execute

Safety:
  * The token goes to git through environment variables only: never on the command
    line, never written to .git/config, and scrubbed from all printed output.
  * Never force-pushes (there is no option for it).
  * Refuses to push a branch whose files include credential files.
"""
import argparse
import base64
import json
import os
import re
import subprocess
import sys
from pathlib import Path

BLOCKED = [
    (r"(^|/)[^/]*\.pat\.json$", "personal access token file"),
    (r"(^|/)repo-config\.json$", "repo config that holds a token"),
    (r"(^|/)\.env$", ".env file"),
    (r"(^|/)gmail_(credentials|token)\.json$", "Gmail credentials"),
    (r"\.(pem|key|pfx|p12)$", "key or certificate file"),
    (r"(^|/)\.?azure-?devops-config\.json$", "Azure DevOps config"),
]
WARN = [(r"(^|/)jobs\.db$", "jobs.db holds personal job-search data")]
PREFERRED_KEYS = ("pat", "token", "personalaccesstoken", "personal_access_token",
                  "accesstoken", "access_token", "password", "secret")


def walk(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(v, str):
                yield str(k), v
            else:
                yield from walk(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from walk(v)


def load_token(path: Path) -> str:
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    pairs = list(walk(data))
    for k, v in pairs:
        if k.lower() in PREFERRED_KEYS and len(v.strip()) >= 20:
            return v.strip()
    for _, v in pairs:
        if len(v.strip()) >= 40 and not re.search(r"\s", v.strip()):
            return v.strip()
    raise ValueError(f"No token-like value found in {path.name}")


class Redactor:
    def __init__(self, token: str, user: str):
        raw = f"{user}:{token}".encode()
        self.secrets = [token, base64.b64encode(raw).decode(),
                        base64.b64encode(f":{token}".encode()).decode()]

    def clean(self, text: str) -> str:
        for s in self.secrets:
            text = text.replace(s, "***REDACTED***")
        return text


def run_git(repo, args, env=None, trust=False):
    cmd = ["git"] + (["-c", "safe.directory=*"] if trust else []) + ["-C", str(repo)] + list(args)
    r = subprocess.run(cmd, capture_output=True, text=True, env=env)
    return r.returncode, r.stdout, r.stderr


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", required=True, help="remote repo URL (no credentials in it)")
    ap.add_argument("--branch", help="branch to push (default: current branch)")
    ap.add_argument("--repo-dir", help="repo to push from (default: the repo this script lives in)")
    ap.add_argument("--pat-file", help="JSON file holding the token (default: first DevOps.pat.json found in a folder above the repo)")
    ap.add_argument("--auth-user", default="", help="HTTP user name: empty for Azure DevOps, x-access-token for GitHub")
    ap.add_argument("--execute", action="store_true", help="really push (default is a dry run)")
    ap.add_argument("--windows-certs", action="store_true",
                    help="verify TLS with the Windows certificate store (fixes 'unable to get local issuer certificate'); verification stays ON")
    ap.add_argument("--trust-directory", action="store_true", help="add safe.directory=* (for sandbox tests only)")
    a = ap.parse_args()

    if re.match(r"^[a-z]+://[^/]*@", a.url, re.I):
        print("ERROR: do not put credentials in the URL."); return 2
    repo = Path(a.repo_dir).resolve() if a.repo_dir else Path(__file__).resolve().parent.parent
    rc, _, err = run_git(repo, ["rev-parse", "--git-dir"], trust=a.trust_directory)
    if rc:
        print(f"ERROR: {repo} is not a git repository."); return 2
    branch = a.branch or run_git(repo, ["rev-parse", "--abbrev-ref", "HEAD"], trust=a.trust_directory)[1].strip()
    if not branch or branch == "HEAD":
        print("ERROR: no branch checked out; pass --branch."); return 2

    rc, out, err = run_git(repo, ["ls-tree", "-r", "--name-only", branch], trust=a.trust_directory)
    if rc:
        print(f"ERROR: branch '{branch}' not found."); return 2
    files = out.splitlines()
    bad = [(f, why) for f in files for pat, why in BLOCKED if re.search(pat, f, re.I)]
    if bad:
        print(f"REFUSING to push '{branch}': it contains credential files:")
        for f, why in bad:
            print(f"   {f}  ({why})")
        print("Remove them from the branch (git rm --cached <file>) and commit, then retry."); return 2
    for f in files:
        for pat, why in WARN:
            if re.search(pat, f, re.I):
                print(f"WARNING: {f} is in this branch ({why}). Fine for a PRIVATE repo only.")

    count = run_git(repo, ["rev-list", "--count", branch], trust=a.trust_directory)[1].strip()
    print(f"Repo      : {repo}\nBranch    : {branch}  ({count} commits, {len(files)} files)\nTarget    : {a.url}")
    print("Latest commits:"); print(run_git(repo, ["log", "--oneline", "-n", "5", branch], trust=a.trust_directory)[1].rstrip())
    print(f"Mode      : {'PUSH (--execute)' if a.execute else 'DRY RUN (add --execute to push)'}")
    print()

    if a.pat_file:
        pat_path = Path(a.pat_file)
    else:  # search only the folders ABOVE the repo, so a stray copy inside it is never used
        pat_path = next((d / "DevOps.pat.json" for d in repo.parents if (d / "DevOps.pat.json").exists()),
                        repo.parent / "DevOps.pat.json")
    print(f"Token file: {pat_path}\n")
    if not pat_path.exists():
        print(f"ERROR: token file not found: {pat_path}"); return 2
    try:
        token = load_token(pat_path)
    except Exception as e:  # message never includes file contents
        print(f"ERROR: {e}"); return 2
    red = Redactor(token, a.auth_user)
    header = "Authorization: Basic " + base64.b64encode(f"{a.auth_user}:{token}".encode()).decode()
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never", GIT_CONFIG_COUNT="1",
               GIT_CONFIG_KEY_0="http.extraheader", GIT_CONFIG_VALUE_0=header)
    # credential.helper= (empty) stops Git Credential Manager from opening account pop-ups
    cfg = ["-c", "credential.helper="] + (["-c", "http.sslBackend=schannel"] if a.windows_certs else [])
    args = cfg + ["push"] + ([] if a.execute else ["--dry-run"]) + ["--porcelain", a.url, f"{branch}:refs/heads/{branch}"]
    rc, out, err = run_git(repo, args, env=env, trust=a.trust_directory)
    print(red.clean(out).rstrip()); 
    if err.strip():
        print(red.clean(err).rstrip())
    text = red.clean(out + err)
    print("\nResult: " + ("OK" if rc == 0 else f"FAILED (git exit {rc})"))
    if rc != 0:
        if re.search(r"SSL certificate problem|certificate verify|CRYPT_E_|SEC_E_UNTRUSTED", text, re.I):
            print("HINT: TLS certificate check failed. Re-run with --windows-certs (uses the Windows certificate store).\n"
                  "      Do NOT turn certificate checking off; that removes the protection for your token.")
        if re.search(r"could not read Username|Authentication failed|HTTP 401|401|403", text, re.I):
            print("HINT: the server did not accept the token in the token file (path shown above).\n"
                  "      Check in Azure DevOps that it is Active, for organization ajfct, with Code (Read & write).")
    return rc


if __name__ == "__main__":
    sys.exit(main())
