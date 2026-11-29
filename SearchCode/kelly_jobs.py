"""Search Kelly Services (myKelly) for technology roles. Output: kelly_jobs_YYYYMMDD.csv
Usage: python kelly_jobs.py [--remote-only]
Site is WordPress/FacetWP and server-rendered, so plain HTTP + HTML parsing works (?_keyword=, ?_remoteon_site=1, ?_paged=N).
Pay is often hourly (W2/1099 contract) -- hourly_to_annual() gives a rough x2080 figure for comparing with salary targets.
"""
import csv, re, sys, time, datetime, requests
from bs4 import BeautifulSoup

BASE = "https://www.mykelly.com/job-search/"
KEYWORDS = ["software", "developer", "devops", "cloud", "security", "architect", "data engineer",
            "platform", "identity", "python", "aws", "azure", "technical program", "engineering manager",
            "infrastructure", "full stack", "director"]
TECH = re.compile(r"software|developer|devops|cloud|security|architect|data (engineer|scien)|\bsre\b|reliab|platform|"
                  r"application|identity|python|java|aws|azure|program manager|infrastructure|full.?stack|"
                  r"engineering manager|director|solutions|machine learning|cyber|\bit\b", re.I)
BAD = re.compile(r"interpreter|cnc|machin|weld|mechanic|assembl|warehouse|nurse|teacher|driver|desktop|electric|"
                 r"manufactur|production|quality|civil|hvac|maintenance|field service|chemical|embedded|plc|hardware", re.I)
UA = {"User-Agent": "Mozilla/5.0"}

def crawl(qs, max_pages=5):
    out = {}
    for p in range(1, max_pages + 1):
        r = requests.get(f"{BASE}?{qs}&_paged={p}", headers=UA, timeout=40)
        if r.status_code != 200: break
        soup = BeautifulSoup(r.text, "html.parser")
        new = 0
        for a in soup.select('a[href*="/job/"]'):
            u = a["href"].split("?")[0]
            if u in out: continue
            c = a
            for _ in range(8):
                c = c.parent
                if c is None: break
                t = " ".join(c.get_text(" ").split())
                if 60 < len(t) < 600:
                    out[u] = t; new += 1; break
        if not new: break
        time.sleep(1)
    return out

def hourly_to_annual(text):
    m = re.search(r"\$?\s*(\d{2,3}(?:\.\d+)?)\s*(?:-|to)?\s*\$?\s*(\d{2,3}(?:\.\d+)?)?\s*(?:/|per)?\s*(?:hr|hour|ph)", text, re.I)
    if not m: return ""
    hi = float(m.group(2) or m.group(1)); return int(hi * 2080)

def main():
    remote_only = "--remote-only" in sys.argv
    jobs = crawl("_remoteon_site=1", 15)
    if not remote_only:
        for k in KEYWORDS: jobs.update(crawl("_keyword=" + requests.utils.quote(k), 3))
    rows = []
    for u, t in jobs.items():
        if TECH.search(t[:100]) and not BAD.search(t[:100]):
            rows.append([t[:100], u, hourly_to_annual(t), t])
    fn = f"kelly_jobs_{datetime.date.today():%Y%m%d}.csv"
    with open(fn, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f); w.writerow(["title_location_pay", "url", "approx_annual_if_hourly", "card_text"]); w.writerows(rows)
    print(f"{len(jobs)} listings crawled, {len(rows)} tech candidates -> {fn}")

if __name__ == "__main__":
    main()
