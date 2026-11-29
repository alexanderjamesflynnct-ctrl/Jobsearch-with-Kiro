r"""
ats_discovery.py - find Core-track openings straight from employers' job boards
(Greenhouse, Lever, Ashby public feeds), filter and score them against
match_profile.json, and add new ones to the tracker.

Run on your PC (the feed hosts are not reachable from the cloud sandbox):

    python ats_discovery.py --check                 # which company slugs resolve?
    python ats_discovery.py                         # DRY RUN: show what would be added
    python ats_discovery.py --execute               # add to jobs.db (Core track)
    python ats_discovery.py --execute --min-score 40 --report today.csv

Writes only job_listings, job_descriptions, kanban_jobs and one searches row. Never deletes.
Listings are skipped if the same id, or the same company+title, already exists.
Standard library only.
"""
import argparse, csv, html, json, re, sqlite3, sys, time, urllib.error, urllib.request
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).parent
UA = "job-tracker-discovery/1.0"


# ------------------------------------------------------------------ fetchers
def _get_json(url, timeout=25):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _post_json(url, payload, timeout=25):
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST",
                                 headers={"User-Agent": UA, "Accept": "application/json", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _text(s):
    s = html.unescape(s or "")
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def fetch_greenhouse(co):
    data = _get_json(f"https://boards-api.greenhouse.io/v1/boards/{co['slug']}/jobs?content=true")
    out = []
    for j in data.get("jobs", []):
        out.append({
            "id": f"ats_gh_{co['slug']}_{j['id']}", "title": j.get("title", ""), "company": co["name"],
            "location": (j.get("location") or {}).get("name", ""), "url": j.get("absolute_url", ""),
            "description": _text(j.get("content")), "posted": (j.get("updated_at") or "")[:10],
            "salary": "", "remote_flag": False, "source": "greenhouse"})
    return out


def fetch_lever(co):
    data = _get_json(f"https://api.lever.co/v0/postings/{co['slug']}?mode=json")
    out = []
    for j in data:
        cat = j.get("categories") or {}
        sal = j.get("salaryRange") or {}
        salary = f"${sal['min']:,} - ${sal['max']:,}" if sal.get("min") and sal.get("max") else ""
        posted = ""
        if j.get("createdAt"):
            posted = datetime.fromtimestamp(j["createdAt"] / 1000, timezone.utc).strftime("%Y-%m-%d")
        out.append({
            "id": f"ats_lv_{co['slug']}_{j['id']}", "title": j.get("text", ""), "company": co["name"],
            "location": cat.get("location", "") or "", "url": j.get("hostedUrl", ""),
            "description": j.get("descriptionPlain") or _text(j.get("description")),
            "posted": posted, "salary": salary,
            "remote_flag": (j.get("workplaceType") == "remote"), "source": "lever"})
    return out


def fetch_ashby(co):
    data = _get_json(f"https://api.ashbyhq.com/posting-api/job-board/{co['slug']}?includeCompensation=true")
    out = []
    for j in data.get("jobs", []):
        comp = (j.get("compensation") or {}).get("compensationTierSummary", "") or ""
        out.append({
            "id": f"ats_ab_{co['slug']}_{j['id']}", "title": j.get("title", ""), "company": co["name"],
            "location": j.get("location", "") or "", "url": j.get("jobUrl", ""),
            "description": j.get("descriptionPlain") or _text(j.get("descriptionHtml")),
            "posted": (j.get("publishedAt") or "")[:10], "salary": comp,
            "remote_flag": bool(j.get("isRemote")), "source": "ashby"})
    return out


WORKDAY_QUERIES = ["director", "vice president", "manager", "architect", "engineer", "developer", "software",
                   "application developer", "programmer", "web programmer", "backend", "frontend",
                   "principal", "lead", "head of", "devops", "cloud", "platform", "technical", "solutions", "program", "delivery", "consultant", "cto"]
WORKDAY_MAX_PAGES = 5  # 20 results per page, per search word


def parse_workday_posted(text):
    t = (text or "").lower()
    today = datetime.now(timezone.utc).date()
    from datetime import timedelta
    if "today" in t:
        return today.isoformat()
    if "yesterday" in t:
        return (today - timedelta(days=1)).isoformat()
    m = re.search(r"(\d+)\+?\s*days? ago", t)
    return (today - timedelta(days=int(m.group(1)))).isoformat() if m else ""


def fetch_workday(co):
    """Workday career sites (co needs host, tenant, site). Searches a few title words, pages through
    results, and returns light listings; descriptions are fetched later only for promising ones."""
    base = f"https://{co['host']}/wday/cxs/{co['tenant']}/{co['site']}"
    posts = {}
    for q in co.get("queries") or WORKDAY_QUERIES:
        for page in range(WORKDAY_MAX_PAGES):
            data = _post_json(base + "/jobs", {"appliedFacets": {}, "limit": 20, "offset": page * 20, "searchText": q})
            got = data.get("jobPostings") or []
            for p in got:
                if p.get("externalPath"):
                    posts[p["externalPath"]] = p
            if len(got) < 20:
                break
            time.sleep(0.2)
    out = []
    for path, p in posts.items():
        reqid = next(iter(p.get("bulletFields") or []), None) or re.sub(r"\W+", "", path)[-24:]
        loc = p.get("locationsText", "") or ""
        out.append({
            "id": f"ats_wd_{co['tenant']}_{reqid}", "title": p.get("title", ""), "company": co["name"],
            "location": loc, "url": f"https://{co['host']}/en-US/{co['site']}{path}", "description": "",
            "posted": parse_workday_posted(p.get("postedOn")), "salary": "",
            "remote_flag": "remote" in loc.lower(), "source": "workday",
            "detail_url": base + path})
    return out


def enrich_workday(job):
    """Fetch the full posting: description, all locations, remote flag."""
    try:
        info = (_get_json(job["detail_url"]).get("jobPostingInfo")) or {}
    except Exception:
        return job
    locs = [info.get("location", "")] + list(info.get("additionalLocations") or [])
    job["location"] = "; ".join(l for l in locs if l) or job["location"]
    job["description"] = _text(info.get("jobDescription"))
    if (info.get("remoteType") or "").lower().startswith("remote"):
        job["remote_flag"] = True
    return job


def workday_from_url(name, url):
    """https://travelers.wd5.myworkdayjobs.com/en-US/External  ->  companies.json entry (or None)."""
    m = re.search(r"https?://([a-z0-9-]+)\.(wd\d+)\.myworkdayjobs\.com/(?:[a-z]{2}-[A-Za-z]{2}/)?([^/?#]+)", url.strip(), re.I)
    if not m:
        return None
    tenant, wd, site = m.group(1), m.group(2), m.group(3)
    return {"name": name or tenant.title(), "ats": "workday", "host": f"{tenant}.{wd}.myworkdayjobs.com",
            "tenant": tenant, "site": site}


FETCHERS = {"greenhouse": fetch_greenhouse, "lever": fetch_lever, "ashby": fetch_ashby, "workday": fetch_workday}


# ------------------------------------------------------------------ filtering / scoring
def parse_salary(text):
    """Return (low, high) dollars from text like '$120,000 - $160,000' or '$120k-$160k'; else None."""
    if not text:
        return None
    vals = []
    for m in re.finditer(r"\$\s?(\d{2,3}(?:,\d{3})+|\d{2,3}(?:\.\d+)?\s?[kK])", text):
        raw = m.group(1).replace(",", "").replace(" ", "")
        v = float(raw[:-1]) * 1000 if raw[-1] in "kK" else float(raw)
        if 30000 <= v <= 1000000:
            vals.append(v)
    if not vals:
        return None
    return min(vals), max(vals)


def _has(text, words):
    t = text.lower()
    return any(re.search(r"(?<![a-z])" + re.escape(w) + r"(?![a-z])", t) for w in words)


def title_ok(title, prof):
    return _has(title, prof["title_include"]) and not _has(title, prof["title_exclude"])


def classify_location(job, prof, lenient=False):
    """Return 'remote', 'local', 'unknown' (lenient only) or None (not acceptable).

    lenient=True is for email alerts, where the alert query already chose the geography and the
    location may be just "United States".
    """
    loc = (job["location"] or "").lower()
    desc_head = (job["description"] or "")[:600].lower()
    is_remote = job["remote_flag"] or "remote" in loc or "anywhere" in loc
    if is_remote:
        if _has(loc, prof["remote_reject_hint"]):
            return None
        return "remote"
    if any(k in loc for k in prof["local_keywords"]):
        return "local"
    if not loc and "remote" in desc_head and not _has(desc_head, prof["remote_reject_hint"]):
        return "remote"
    if lenient and (loc.strip() in ("", "united states", "usa", "us", "united states of america")
                    or re.match(r"^\d+ locations?$", loc.strip())):
        return "unknown"
    return None


def score(job, prof, loc_class, sal):
    t = job["title"].lower()
    pts = 0
    for word, p in prof["level_points"]:
        if _has(t, [word]):
            pts = max(pts, p)
    d = (job["title"] + " " + (job["description"] or "")).lower()
    stack = 0
    for kw, p in prof["stack_keywords"].items():
        if kw in d:
            stack += p
    pts += min(stack, 40)
    pts += {"remote": 15, "local": 12}.get(loc_class, 6)
    if sal:
        pts += 10 if sal[1] >= prof["target_salary"] else 5
    return min(100, pts)


def resume_version(title, prof):
    """Pick the resume file suffix: VP, Director, Manager or SeniorDev (developer/architect/lead)."""
    t = title.lower()
    rv = prof["resume_versions"]
    if _has(t, ["vice president", "vp", "chief"]):
        return rv["vp"]
    if _has(t, ["director", "head of"]):
        return rv["director"]
    if _has(t, ["manager"]):
        return rv["manager"]
    return rv["developer"]


def evaluate(job, prof, lenient=False):
    """Return dict with keep flag and reason."""
    if not title_ok(job["title"], prof):
        return {"keep": False, "why": "title"}
    loc_class = classify_location(job, prof, lenient)
    if not loc_class:
        return {"keep": False, "why": "location"}
    sal = parse_salary(job["salary"]) or parse_salary((job["description"] or ""))
    if sal and sal[1] < prof["min_salary"]:
        return {"keep": False, "why": "salary"}
    return {"keep": True, "loc_class": loc_class, "salary": sal,
            "score": score(job, prof, loc_class, sal), "resume": resume_version(job["title"], prof)}


# ------------------------------------------------------------------ database
def existing_keys(conn):
    ids = {r[0] for r in conn.execute("SELECT id FROM job_listings")}
    ct = {((r[0] or "").strip().lower(), (r[1] or "").strip().lower())
          for r in conn.execute("SELECT company, title FROM job_listings")}
    return ids, ct


def ensure_pay_columns(conn):
    have = {r[1] for r in conn.execute("PRAGMA table_info(job_listings)")}
    for c in ("salary_min", "salary_max"):
        if c not in have:
            conn.execute(f"ALTER TABLE job_listings ADD COLUMN {c} INTEGER")


MIGRATION_CMD = r"python SearchCode\migrations\20261124_split_job_descriptions.py --apply"


def require_split_schema(conn):
    """Refuse to write to a pre-split DB (job_listings still has a description column)."""
    if any(r[1] == "description" for r in conn.execute("PRAGMA table_info(job_listings)")):
        raise SystemExit("[ERR-JOBS-003] job_listings still has a description column (pre-split layout). "
                         f"Stop the app and scrapers, then run from the JS folder: {MIGRATION_CMD}")


def save(conn, picked, track):
    require_split_schema(conn)
    ensure_pay_columns(conn)
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    cur = conn.execute("INSERT INTO searches (searched_at, keywords, location, country, track) VALUES (?,?,?,?,?)",
                       (now, "ATS discovery", "US / remote", "us", track))
    sid = cur.lastrowid
    for j, ev in picked:
        salary = f"${ev['salary'][0]:,.0f} - ${ev['salary'][1]:,.0f}" if ev["salary"] else (j["salary"] or None)
        cur = conn.execute("""INSERT OR IGNORE INTO job_listings
            (id, search_id, searched_at, date_posted, country, title, company, location, job_type,
             salary, url, source, is_remote, salary_min, salary_max) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (j["id"], sid, now, j["posted"] or None, "us", j["title"], j["company"], j["location"], None,
             salary, j["url"], j["source"], "remote" if ev["loc_class"] == "remote" else None,
             int(ev["salary"][0]) if ev["salary"] else None, int(ev["salary"][1]) if ev["salary"] else None))
        if cur.rowcount and j["description"]:  # description text lives in its own table (upsert)
            conn.execute("""INSERT INTO job_descriptions (job_id, description) VALUES (?, ?)
                ON CONFLICT(job_id) DO UPDATE SET description = excluded.description""",
                (j["id"], j["description"]))
        conn.execute("""INSERT OR IGNORE INTO kanban_jobs
            (job_listing_id, status, updated_at, track, resume_version, match_score) VALUES (?,?,?,?,?,?)""",
            (j["id"], "Searched/Found", now, track, ev["resume"], ev["score"]))
    conn.commit()
    return sid


# ------------------------------------------------------------------ company finder
SUFFIXES = {"inc", "llc", "corp", "corporation", "co", "company", "group", "technologies", "technology", "solutions", "ltd"}


def slug_candidates(name):
    words = re.sub(r"[^a-z0-9 ]", " ", name.lower()).split()
    core = [w for w in words if w not in SUFFIXES] or words
    out = []
    for cand in ("".join(core), "-".join(core), core[0], "".join(words), "-".join(words)):
        if cand and cand not in out:
            out.append(cand)
    return out


# Cheap existence checks (no full job download) used only by --find / --find-file.
PROBES = {
    "greenhouse": lambda co: _get_json(f"https://boards-api.greenhouse.io/v1/boards/{co['slug']}"),
    "lever": lambda co: _get_json(f"https://api.lever.co/v0/postings/{co['slug']}?mode=json&limit=1"),
    "ashby": lambda co: _get_json(f"https://api.ashbyhq.com/posting-api/job-board/{co['slug']}"),
}


def find_company(name):
    """Try likely board names on Greenhouse, Lever and Ashby. Returns a companies.json entry or None."""
    for slug in slug_candidates(name):
        for ats, probe in PROBES.items():
            try:
                probe({"name": name, "slug": slug})
            except Exception:
                continue
            print(f"  found      {name}: {ats} / {slug}")
            return {"name": name, "ats": ats, "slug": slug}
    print(f"  not found  {name}")
    return None


def find_many(names, workers=6):
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=workers) as ex:
        return [e for e in ex.map(find_company, names) if e]


# ------------------------------------------------------------------ main
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", default=str(HERE / "jobs.db"))
    ap.add_argument("--companies", default=str(HERE / "companies.json"))
    ap.add_argument("--profile", default=str(HERE / "match_profile.json"))
    ap.add_argument("--track", default="Core")
    ap.add_argument("--min-score", type=int, default=45, help="skip matches below this score (default 45)")
    ap.add_argument("--execute", action="store_true", help="write to the database (default is a dry run)")
    ap.add_argument("--check", action="store_true", help="only test each company's feed and exit")
    ap.add_argument("--report", help="also write the picked jobs to this CSV file")
    ap.add_argument("--delay", type=float, default=0.5, help="seconds between companies")
    ap.add_argument("--find", help='comma-separated company names to look up, e.g. --find "Stamford Health, Gartner"')
    ap.add_argument("--find-file", help="text file with one company name per line (# for comments); looks them all up")
    ap.add_argument("--max-details", type=int, default=1500, help="max Workday job descriptions to read per run")
    ap.add_argument("--add-url", help='Workday careers URLs, e.g. "Travelers=https://travelers.wd5.myworkdayjobs.com/External, Other=https://..."')
    ap.add_argument("--add", action="store_true", help="with --find/--find-file: append the ones found to companies.json")
    a = ap.parse_args(argv)

    if a.add_url:
        entries = []
        for part in a.add_url.split(","):
            if not part.strip():
                continue
            head = part.split("://")[0]
            name, url = (part.split("=", 1) if "=" in head else ("", part))
            e = workday_from_url(name.strip(), url)
            print(("  ok   " + e["name"] + "  " + e["host"] + "/" + e["site"]) if e else "  could not read a Workday address from: " + part.strip())
            if e:
                entries.append(e)
        if entries:
            data = json.loads(Path(a.companies).read_text(encoding="utf-8"))
            have = {c.get("host") for c in data["companies"]}
            new = [e for e in entries if e["host"] not in have]
            data["companies"] += new
            Path(a.companies).write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
            print(f"Added {len(new)} to {a.companies}")
        return 0

    if a.find or a.find_file:
        names = [n.strip() for n in (a.find or "").split(",") if n.strip()]
        if a.find_file:
            names += [l.strip() for l in Path(a.find_file).read_text(encoding="utf-8").splitlines()
                      if l.strip() and not l.strip().startswith("#")]
        names = list(dict.fromkeys(names))
        print(f"Looking up {len(names)} companies...")
        found = find_many(names)
        print(f"\nFound {len(found)} of {len(names)}.")
        if a.add and found:
            data = json.loads(Path(a.companies).read_text(encoding="utf-8"))
            have = {(c["ats"], c["slug"]) for c in data["companies"]}
            new = [e for e in found if (e["ats"], e["slug"]) not in have]
            data["companies"] += new
            Path(a.companies).write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
            print(f"Added {len(new)} to {a.companies}")
        elif found:
            print("Run again with --add to save these to companies.json")
        return 0

    prof = json.loads(Path(a.profile).read_text(encoding="utf-8"))
    cos = json.loads(Path(a.companies).read_text(encoding="utf-8"))["companies"]

    jobs, bad = [], []

    def fetch_one(co):
        try:
            return co, FETCHERS[co["ats"]](co), None
        except Exception as e:  # HTTP error, network, cert, parse
            return co, None, e

    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=6) as ex:
        for co, got, err in ex.map(fetch_one, cos):
            if err is None:
                print(f"  ok   {co['name']:<24} {co['ats']:<10} {len(got):>4} openings")
                jobs += got
            elif isinstance(err, urllib.error.HTTPError):
                print(f"  FAIL {co['name']:<24} {co['ats']:<10} HTTP {err.code} (address wrong?)")
                bad.append(co["name"])
            else:
                print(f"  FAIL {co['name']:<24} {co['ats']:<10} {type(err).__name__}: {err}")
                bad.append(co["name"])
    if a.check:
        print(f"\n{len(cos) - len(bad)} of {len(cos)} feeds resolved.")
        return 0

    conn = sqlite3.connect(a.db)
    conn.execute("PRAGMA foreign_keys = ON")
    ids, ct = existing_keys(conn)
    why = {}

    def bump(k):
        why[k] = why.get(k, 0) + 1

    # pass 1: drop what is already tracked or clearly unsuitable
    cands = []
    for j in jobs:
        key = (j["company"].strip().lower(), j["title"].strip().lower())
        if j["id"] in ids or key in ct:
            bump("already tracked"); continue
        ev = evaluate(j, prof, lenient=(j["source"] == "workday"))
        if not ev["keep"]:
            bump(ev["why"]); continue
        cands.append((j, key))

    # pass 2: fetch full postings for promising Workday jobs (better location, pay and stack data)
    todo = [j for j, _ in cands if j.get("detail_url")][:a.max_details]
    if todo:
        print(f"Reading {len(todo)} Workday job descriptions...")
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(max_workers=6) as ex:
            list(ex.map(enrich_workday, todo))

    picked = []
    for j, key in cands:
        if key in ct:
            bump("already tracked"); continue
        ev = evaluate(j, prof)
        if not ev["keep"]:
            bump(ev["why"]); continue
        if ev["score"] < a.min_score:
            bump("low score"); continue
        picked.append((j, ev))
        ct.add(key)
    picked.sort(key=lambda p: -p[1]["score"])

    print(f"\nFetched {len(jobs)} openings. Skipped: " + (", ".join(f"{v} {k}" for k, v in why.items()) or "none"))
    print(f"New matches: {len(picked)}   Mode: {'EXECUTE' if a.execute else 'DRY RUN (add --execute to save)'}\n")
    for j, ev in picked[:25]:
        sal = f"${ev['salary'][0]/1000:.0f}-{ev['salary'][1]/1000:.0f}K" if ev["salary"] else "salary n/a"
        print(f"  {ev['score']:>3}  {j['company']:<16} {j['title'][:52]:<52} {ev['loc_class']:<6} {sal:<12} {ev['resume']}")
    if len(picked) > 25:
        print(f"  ... and {len(picked) - 25} more")

    if a.report:
        with open(a.report, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["score", "company", "title", "location", "class", "salary", "resume", "url"])
            for j, ev in picked:
                w.writerow([ev["score"], j["company"], j["title"], j["location"], ev["loc_class"],
                            j["salary"] or ev["salary"] or "", ev["resume"], j["url"]])
        print(f"\nReport written: {a.report}")
    if a.execute and picked:
        sid = save(conn, picked, a.track)
        print(f"\nSaved {len(picked)} listings to {a.db} under track '{a.track}' (search #{sid}).")
    conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
