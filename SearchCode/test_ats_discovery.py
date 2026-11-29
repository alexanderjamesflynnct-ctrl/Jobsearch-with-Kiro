"""Offline test for ats_discovery.py using fake feeds and a throwaway copy of the schema."""
import json, sqlite3, sys, tempfile
from pathlib import Path
import ats_discovery as ad

HERE = Path(__file__).parent
prof = json.loads((HERE / "match_profile.json").read_text(encoding="utf-8"))

def job(title, loc, desc="", salary="", remote=False, jid=None):
    return {"id": jid or "ats_t_" + title, "title": title, "company": "Acme", "location": loc, "url": "http://x",
            "description": desc, "posted": "2026-11-01", "salary": salary, "remote_flag": remote, "source": "test"}

cases = [
    ("Director of Engineering", "Remote - US", ".NET C# Azure", "", False, True),
    ("Software Architect", "Stamford, CT", "AWS React", "$150,000 - $190,000", False, True),
    ("Senior .NET Developer", "Remote - EMEA", "C#", "", True, False),      # wrong region
    ("Engineering Manager", "San Francisco, CA", "", "", False, False),      # not local, not remote
    ("Sales Engineer", "Remote - US", "", "", True, False),                  # excluded title
    ("Engineering Manager", "New York, NY", "", "$80,000 - $100,000", False, False),  # salary too low
    ("VP Engineering", "Philadelphia, PA", "security cloud", "", False, True),
]
fail = 0
for t, loc, d, s, r, want in cases:
    ev = ad.evaluate(job(t, loc, d, s, r), prof)
    ok = ev["keep"] == want
    fail += not ok
    print(("PASS" if ok else "FAIL"), t, "|", loc, "->", ev)

assert ad.parse_salary("pay $120k-$160k") == (120000.0, 160000.0)
assert ad.parse_salary("no pay info") is None
for title, want in [("VP Engineering","VP"),("Vice President, Technology","VP"),("Director of Engineering","Director"),
                    ("Head of Platform","Director"),("Engineering Manager","Manager"),
                    ("Software Architect","SeniorDev"),("Senior .NET Developer","SeniorDev"),("Lead Developer","SeniorDev")]:
    got = ad.resume_version(title, prof); assert got == want, (title, got, want)

# end-to-end save into a temp DB built from the live schema
live = HERE / "schema.sql"
with tempfile.TemporaryDirectory() as td:
    dbp = Path(td) / "t.db"
    c = sqlite3.connect(dbp); c.executescript(live.read_text(encoding="utf-8")); c.commit(); c.close()
    c = sqlite3.connect(dbp); c.execute("PRAGMA foreign_keys=ON")
    picked = [(job("Director of Engineering", "Remote - US", ".NET"), ad.evaluate(job("Director of Engineering", "Remote - US", ".NET"), prof))]
    ad.save(c, picked, "Core")
    row = c.execute("select k.track,k.match_score,k.resume_version,l.source from kanban_jobs k join job_listings l on l.id=k.job_listing_id").fetchone()
    print("saved row:", row)
    pj = ad.evaluate(job("Director of Engineering", "Remote - US", "pay $150,000 - $190,000"), prof)
    ad.save(c, [(dict(job("VP Platform", "Remote - US", "x"), id="ats_t_pay"), pj)], "Core")
    assert c.execute("select salary_min, salary_max from job_listings where id='ats_t_pay'").fetchone() == (150000, 190000)
    assert row[0] == "Core" and row[2] == "Director"
    ids, ct = ad.existing_keys(c)
    assert ("acme", "director of engineering") in ct
assert ad.slug_candidates("Stamford Health, Inc.")[:2] == ["stamfordhealth", "stamford-health"]
_orig = dict(ad.PROBES)
def _nf(co): raise RuntimeError("404")
ad.PROBES.update({"greenhouse": _nf, "lever": lambda co: [] if co["slug"] == "acme-widgets" else _nf(co), "ashby": _nf})
assert ad.find_company("Acme Widgets Inc") == {"name": "Acme Widgets Inc", "ats": "lever", "slug": "acme-widgets"}
assert ad.find_company("Nope Nothing") is None
assert [e["slug"] for e in ad.find_many(["Acme Widgets", "Nope Nothing"])] == ["acme-widgets"]
ad.PROBES.update(_orig)

# ---- Workday
e = ad.workday_from_url("Travelers", "https://travelers.wd5.myworkdayjobs.com/en-US/External?x=1")
assert e == {"name": "Travelers", "ats": "workday", "host": "travelers.wd5.myworkdayjobs.com", "tenant": "travelers", "site": "External"}, e
assert ad.workday_from_url("", "https://example.com/careers") is None
assert ad.parse_workday_posted("Posted Today") != "" and ad.parse_workday_posted("Posted 30+ Days Ago") != ""
assert ad.parse_workday_posted("something else") == ""

_pj, _gj = ad._post_json, ad._get_json
def fake_post(url, payload, timeout=25):
    assert url.endswith("/wday/cxs/acme/Ext/jobs"), url
    if payload["searchText"] != "director":
        return {"jobPostings": []}
    return {"total": 2, "jobPostings": [
        {"title": "Director, Cloud Engineering", "externalPath": "/job/NY/Director_R1", "locationsText": "2 Locations", "postedOn": "Posted Today", "bulletFields": ["R1"]},
        {"title": "Director of Sales", "externalPath": "/job/NY/Sales_R2", "locationsText": "San Jose, CA", "postedOn": "Posted 3 Days Ago", "bulletFields": ["R2"]}]}
def fake_get(url, timeout=25):
    return {"jobPostingInfo": {"location": "Stamford, CT", "additionalLocations": ["Remote, USA"],
            "jobDescription": "<p>Lead our .NET and Azure platform. Pay $170,000 - $210,000.</p>", "remoteType": "Remote"}}
ad._post_json, ad._get_json = fake_post, fake_get
co = {"name": "Acme", "ats": "workday", "host": "acme.wd5.myworkdayjobs.com", "tenant": "acme", "site": "Ext"}
wj = ad.fetch_workday(co)
assert len(wj) == 2 and wj[0]["id"] == "ats_wd_acme_R1" and wj[0]["url"] == "https://acme.wd5.myworkdayjobs.com/en-US/Ext/job/NY/Director_R1", wj
pre = ad.evaluate(wj[0], prof, lenient=True)
assert pre["keep"], pre                                   # '2 Locations' survives the first pass
assert not ad.evaluate(wj[1], prof, lenient=True)["keep"]  # San Jose + Sales is dropped
ad.enrich_workday(wj[0])
post = ad.evaluate(wj[0], prof)
assert post["keep"] and post["resume"] == "Director" and post["salary"] == (170000.0, 210000.0), post
ad._post_json, ad._get_json = _pj, _gj
print("workday: OK", post["score"])
print("ALL PASSED" if not fail else f"{fail} FAILED")
sys.exit(1 if fail else 0)
