r"""
backfill_scores.py - give every kanban card with a NULL match_score the same score the
ATS discovery uses (ats_discovery.score + match_profile.json).

    python backfill_scores.py                       # DRY RUN, Applied cards only
    python backfill_scores.py --statuses Applied Failed
    python backfill_scores.py --execute             # write scores (makes jobs.db.bak first)

Only fills NULL match_score values; never changes existing scores, titles or statuses.
Cards whose listing has no description score on title/level/location/pay only.
"""
import argparse, json, shutil, sqlite3, statistics
from collections import Counter
from pathlib import Path
import ats_discovery as ad

HERE = Path(__file__).parent
ap = argparse.ArgumentParser()
ap.add_argument("--statuses", nargs="+", default=["Applied"])
ap.add_argument("--execute", action="store_true")
a = ap.parse_args()

prof = json.loads((HERE / "match_profile.json").read_text(encoding="utf-8"))
db = HERE / "jobs.db"
if a.execute:
    shutil.copy(db, str(db) + ".bak")
conn = sqlite3.connect(db if a.execute else f"file:{db}?mode=ro", uri=not a.execute)
q = f"""SELECT k.id, j.title, j.company, j.location, j.salary, d.description, j.is_remote,
               j.salary_min, j.salary_max
        FROM kanban_jobs k JOIN job_listings j ON j.id = k.job_listing_id
        LEFT JOIN job_descriptions d ON d.job_id = j.id
        WHERE k.match_score IS NULL AND k.status IN ({','.join('?'*len(a.statuses))})"""
rows = conn.execute(q, a.statuses).fetchall()
out, loc_counts, nodesc = [], Counter(), 0
for kid, title, company, loc, salary, desc, is_remote, smin, smax in rows:
    job = {"title": title or "", "company": company or "", "location": loc or "", "description": desc or "",
           "salary": salary or "", "remote_flag": (is_remote or "").lower() == "remote"}
    lc = ad.classify_location(job, prof, lenient=True) or "unknown"
    sal = (smin, smax) if smin and smax else (ad.parse_salary(job["salary"]) or ad.parse_salary(job["description"]))
    s = ad.score(job, prof, lc, sal)
    loc_counts[lc] += 1
    nodesc += not desc
    out.append((s, kid, title, company))
print(f"{len(rows)} cards without a score (statuses: {a.statuses}); {nodesc} have no description")
if out:
    sc = [o[0] for o in out]
    print("score min/median/max:", min(sc), statistics.median(sc), max(sc), "| location classes:", dict(loc_counts))
    b = Counter(min(s // 10 * 10, 90) for s in sc)
    print("buckets:", {f"{k}-{k+9}": b[k] for k in sorted(b)})
    for s, kid, t, c in sorted(out, reverse=True)[:5] + sorted(out)[:5]:
        print(f"  {s:3d}  {kid}  {c} | {t}")
if a.execute:
    conn.executemany("UPDATE kanban_jobs SET match_score=? WHERE id=? AND match_score IS NULL", [(s, k) for s, k, _, _ in out])
    conn.commit()
    print("WROTE", len(out), "scores. Backup: jobs.db.bak")
