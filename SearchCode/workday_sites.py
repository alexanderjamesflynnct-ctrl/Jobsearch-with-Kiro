#!/usr/bin/env python3
"""Workday master list: merge, discover site paths, liveness check.

  python workday_sites.py merge [--names theirstack_export.csv]   # fold in companies.json + seeds + extra names
  python workday_sites.py discover [--limit N]                    # find host/site for entries missing them
  python workday_sites.py check [--workers 8]                     # POST the CxS jobs endpoint, record alive/dead + job count
  python workday_sites.py export                                  # write alive entries to workday_alive_companies.json (companies.json format)
  python workday_sites.py stats

Needs only the standard library. Run it from a machine that can reach *.myworkdayjobs.com.
"""
import argparse, csv, json, re, sys, time, urllib.request, urllib.error
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).parent
MASTER = HERE / "workday_sites.json"
UA = {"User-Agent": "Mozilla/5.0 (job-search-tracker)", "Accept": "application/json"}
WD_HOSTS = ["wd5", "wd1", "wd3", "wd12", "wd501", "wd503", "wd2", "wd4", "wd103", "wd102"]


def now(): return datetime.now(timezone.utc).isoformat(timespec="seconds")


def load():
    return json.loads(MASTER.read_text(encoding="utf-8")) if MASTER.exists() else {"sites": []}


def save(d):
    d["updated"] = now()
    MASTER.write_text(json.dumps(d, indent=2, ensure_ascii=False), encoding="utf-8")


def slug(name):
    n = re.sub(r"\b(inc|llc|corp|corporation|co|company|the|group|holdings|ltd|plc)\b\.?", "", name.lower())
    return re.sub(r"[^a-z0-9]", "", n)


def key(e): return e.get("tenant") or slug(e["name"])


def find(d, e):
    k = key(e)
    for s in d["sites"]:
        if key(s) == k or slug(s["name"]) == slug(e["name"]):
            return s


def add(d, e, src):
    s = find(d, e)
    if s:
        for f in ("host", "tenant", "site"):
            if e.get(f) and not s.get(f): s[f] = e[f]
        if src not in s["sources"]: s["sources"].append(src)
    else:
        e.setdefault("sources", []); e["sources"].append(src); e.setdefault("status", "unchecked")
        d["sites"].append(e)


def http(url, data=None, timeout=15):
    req = urllib.request.Request(url, headers=UA if data is None else {**UA, "Content-Type": "application/json"},
                                 data=json.dumps(data).encode() if data is not None else None)
    return urllib.request.urlopen(req, timeout=timeout)


def cmd_merge(a):
    d = load()
    seed = json.loads((HERE / "workday_seed.json").read_text(encoding="utf-8"))
    for src, rows in seed.items():
        for r in rows: add(d, dict(r), src)
    cj = HERE / "companies.json"
    if cj.exists():
        for c in json.loads(cj.read_text(encoding="utf-8"))["companies"]:
            if c.get("ats") == "workday":
                add(d, {"name": c["name"], "host": c["host"], "tenant": c["tenant"], "site": c["site"]}, "companies.json")
    if a.names:
        with open(a.names, encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
            col = next((c for c in (rows[0] if rows else {}) if c.lower() in ("name", "company", "company_name")), None)
            names = [r[col] for r in rows] if col else []
        if not names:  # plain text, one per line
            names = [l.strip() for l in open(a.names, encoding="utf-8") if l.strip() and not l.startswith("#")]
        for n in names: add(d, {"name": n}, "names:" + Path(a.names).name)
    save(d); cmd_stats(a)


def probe_root(tenant, wd):
    """GET the tenant root; Workday redirects to /<locale>/<site>. Returns (host, site) or None."""
    host = f"{tenant}.{wd}.myworkdayjobs.com"
    try:
        r = http(f"https://{host}/", timeout=10)
        m = re.search(r"myworkdayjobs\.com/(?:[a-z]{2}-[A-Za-z]{2}/)?([^/?#]+)", r.geturl())
        if m and m.group(1).lower() not in ("login", "wday"): return host, m.group(1)
    except urllib.error.HTTPError:
        pass
    except Exception:
        pass
    return None


def discover_one(e):
    cands = [e["tenant"]] if e.get("tenant") else list(dict.fromkeys([slug(e["name"]), slug(e["name"]).replace("and", "")]))
    for t in cands:
        for wd in ([e["host"].split(".")[1]] if e.get("host") else WD_HOSTS):
            r = probe_root(t, wd)
            if r:
                e.update(host=r[0], tenant=t, site=r[1], status="discovered"); return e
            time.sleep(0.1)
    e["status"] = "not_found"; return e


def cmd_discover(a):
    d = load()
    todo = [s for s in d["sites"] if not (s.get("host") and s.get("site")) and s.get("status") != "not_found"]
    todo = todo[: a.limit] if a.limit else todo
    print(f"discovering {len(todo)} entries")
    with ThreadPoolExecutor(a.workers) as ex:
        for i, e in enumerate(ex.map(discover_one, todo), 1):
            print(f"{i}/{len(todo)} {e['name']}: {e['status']} {e.get('host','')}/{e.get('site','')}")
    save(d)


def check_one(e):
    if not (e.get("host") and e.get("site")):
        return e
    url = f"https://{e['host']}/wday/cxs/{e['tenant']}/{e['site']}/jobs"
    try:
        r = http(url, {"appliedFacets": {}, "limit": 1, "offset": 0, "searchText": ""})
        j = json.loads(r.read())
        e.update(status="alive", job_count=j.get("total"), error=None)
    except urllib.error.HTTPError as x:
        e.update(status="dead", error=f"HTTP {x.code}", job_count=None)
    except Exception as x:
        e.update(status="error", error=str(x)[:120], job_count=None)
    e["checked_at"] = now(); return e


def cmd_check(a):
    d = load()
    todo = [s for s in d["sites"] if s.get("host") and s.get("site")]
    print(f"checking {len(todo)} sites")
    with ThreadPoolExecutor(a.workers) as ex:
        for e in ex.map(check_one, todo):
            print(f"{e['status']:6} {e.get('job_count')!s:>6}  {e['name']}  ({e.get('error') or ''})")
    save(d); cmd_stats(a)


def cmd_export(a):
    d = load()
    out = [{"name": s["name"], "ats": "workday", "host": s["host"], "tenant": s["tenant"], "site": s["site"]}
           for s in d["sites"] if s.get("status") == "alive"]
    (HERE / "workday_alive_companies.json").write_text(json.dumps({"companies": out}, indent=2), encoding="utf-8")
    print(f"wrote {len(out)} alive entries to workday_alive_companies.json (merge into companies.json 'companies')")


def cmd_stats(a):
    d = load(); from collections import Counter
    print(len(d["sites"]), "entries;", dict(Counter(s.get("status") for s in d["sites"])))


if __name__ == "__main__":
    p = argparse.ArgumentParser(); p.add_argument("cmd", choices=["merge", "discover", "check", "export", "stats"])
    p.add_argument("--names"); p.add_argument("--limit", type=int); p.add_argument("--workers", type=int, default=8)
    a = p.parse_args(); globals()["cmd_" + a.cmd](a)
