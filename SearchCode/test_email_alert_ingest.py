"""Offline test: parse real alert emails already stored in jobs.db (read-only) and score them."""
import json, sqlite3, sys
from pathlib import Path
import email_alert_ingest as ei, ats_discovery as ad

HERE = Path(__file__).parent
prof = json.loads((HERE / "match_profile.json").read_text(encoding="utf-8"))

# synthetic sample (no personal data) - exact LinkedIn layout
SAMPLE = """Your job alert for Senior Software Engineer in New York City Metropolitan Area
New jobs match your preferences.
Manage alerts: https://www.linkedin.com/comm/jobs/alerts?x=1

Director of Engineering
Acme Corp
New York, NY
This company is actively hiring
View job: https://www.linkedin.com/comm/jobs/view/111/?trackingId=abc
---------------------------------------------------------
Sales Engineer
Foo Inc
Remote
View job: https://www.linkedin.com/comm/jobs/view/222/?trackingId=abc
---------------------------------------------------------
Lead .NET Developer (Remote)
Bar LLC
United States
3 school alumni
Apply with resume & profile
View job: https://www.linkedin.com/comm/jobs/view/333/?trackingId=abc
---------------------------------------------------------
See all jobs on LinkedIn: https://www.linkedin.com/comm/jobs/search
"""
jobs = ei.parse_linkedin(SAMPLE)
assert [j["id"] for j in jobs] == ["li_111", "li_222", "li_333"], jobs
assert jobs[0]["title"] == "Director of Engineering" and jobs[0]["company"] == "Acme Corp" and jobs[0]["location"] == "New York, NY"
assert jobs[2]["company"] == "Bar LLC" and jobs[2]["url"] == "https://www.linkedin.com/jobs/view/333"
def ev(j):
    j = dict(j, description="", salary="", posted="", remote_flag="remote" in j["location"].lower()); return ad.evaluate(j, prof, lenient=True)
r = [ev(j) for j in jobs]
assert r[0]["keep"] and r[0]["resume"] == "Director"
assert not r[1]["keep"]                      # Sales Engineer excluded
assert r[2]["keep"] and r[2]["resume"] == "SeniorDev"
print("synthetic LinkedIn: OK", [(x.get("score"), x.get("loc_class")) for x in r])

hj = ei.parse_hackajob("Here's why I flagged Manager, IT Delivery at Vanguard\n\nI found a role at Vanguard that I think is worth your time — they're looking for a Manager, IT Delivery ( https://hackajob.com/sso/x?y=1 ) and\n\nOn-site / Hybrid · Malvern, United States\n")
assert hj and hj[0]["title"] == "Manager, IT Delivery" and hj[0]["company"] == "Vanguard", hj
print("hackajob: OK", hj[0]["company"], "|", hj[0]["location"])

# real stored emails, if the live DB is next to us
db = HERE / "jobs.db"
if db.exists():
    c = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    rows = c.execute("select from_addr,subject,body_text from email_messages where from_addr like '%linkedin.com' and from_addr like 'job%'").fetchall()
    n = kept = 0
    for frm, subj, body in rows:
        for j in ei.parse_message(frm, subj, body or "", ""):
            n += 1; kept += ev(j)["keep"]
    print(f"real stored LinkedIn alerts: {len(rows)} emails -> {n} jobs parsed, {kept} pass filters")
print("ALL PASSED")
