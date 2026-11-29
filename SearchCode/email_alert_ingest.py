r"""
email_alert_ingest.py - turn job-alert EMAILS (LinkedIn, hackajob, Indeed, Dice, ZipRecruiter,
TheLadders...) into scored Core-track listings in the tracker.

Uses the Gmail access you already set up for gmail_tracker.py (read-only; see GMAIL_SETUP.md).

    python email_alert_ingest.py                    # DRY RUN, last 3 days of alert mail
    python email_alert_ingest.py --days 7 --execute # save new matches
    python email_alert_ingest.py --min-score 30 --report alerts.csv

Each alert is parsed into title / company / location / link, de-duplicated against everything
already in the tracker (LinkedIn job ids and company+title), filtered and scored with
match_profile.json, and saved with status 'Searched/Found', a match_score and the suggested
resume (VP / Director / Manager / SeniorDev). Nothing is deleted. Standard library plus the
Google client libraries gmail_tracker.py already uses.
"""
import argparse, base64, csv, html, re, sqlite3, sys, time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from pathlib import Path

import ats_discovery as ad

HERE = Path(__file__).parent

# sender substring -> parser name. Anything else falls back to the generic link parser.
SENDER_DOMAINS = ["linkedin.com", "hackajob.com", "indeed.com", "dice.com", "ziprecruiter.com",
                  "theladders.com", "builtin.com", "wellfound.com", "themuse.com", "glassdoor.com"]
NOISE = re.compile(r"^(this company is actively hiring|\d+ (school )?alumni|apply with resume|easy apply|"
                   r"be an early applicant|promoted|actively recruiting|\d+ (connection|applicant)|"
                   r"see all jobs|view job|new jobs|manage alerts|your job alert|-{3,}|unsubscribe)", re.I)


# ------------------------------------------------------------------ parsers
def clean_url_linkedin(jid):
    return f"https://www.linkedin.com/jobs/view/{jid}"


def parse_linkedin(text):
    """LinkedIn alert emails (plain text): [title, company, location, ..noise.., 'View job: <url>']."""
    out, buf, seen = [], [], set()
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        m = re.match(r"view job:?\s*(https?://\S+)", line, re.I)
        if m:
            idm = re.search(r"/jobs/view/(\d+)", m.group(1))
            fields = [html.unescape(re.sub(r"<[^>]+>", "", b)).strip() for b in buf if not NOISE.match(b)]
            fields = [f for f in fields if f and "http" not in f]
            if idm and len(fields) >= 3 and idm.group(1) not in seen:
                seen.add(idm.group(1))
                title, company, location = fields[-3], fields[-2], fields[-1]
                out.append({"id": f"li_{idm.group(1)}", "title": title, "company": company,
                            "location": location, "url": clean_url_linkedin(idm.group(1)),
                            "source": "linkedin"})
            buf = []
            continue
        if NOISE.match(line):
            if line.startswith("---"):
                buf = []
            continue
        buf.append(line)
        buf = buf[-6:]
    return out


def parse_hackajob(text, subject=""):
    """hackajob: one flagged role per email."""
    t = re.search(r"looking for an? (.+?) \(\s*(https?://\S+?)\s*\)", text)
    if not t:
        return []
    title, url = t.group(1).strip(), t.group(2)
    company = ""
    cm = re.search(r"flagged .+? at (.+)", text.split("\n", 1)[0]) or re.search(r"role at (.+?) that", text)
    if cm:
        company = cm.group(1).strip()
    lm = re.search(r"(?:On-site|Hybrid|Remote)[^\n·]*·\s*([^\n]+)", text)
    location = lm.group(0).replace("·", "-").strip() if lm else ""
    return [{"id": "hj_" + re.sub(r"\W+", "", url)[-24:], "title": title, "company": company or "(hackajob)",
             "location": location, "url": url, "source": "hackajob"}]


class _Links(HTMLParser):
    def __init__(self):
        super().__init__(); self.links, self._href, self._txt = [], None, []
    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self._href, self._txt = dict(attrs).get("href"), []
    def handle_data(self, d):
        if self._href is not None:
            self._txt.append(d)
    def handle_endtag(self, tag):
        if tag == "a" and self._href:
            self.links.append((self._href, re.sub(r"\s+", " ", "".join(self._txt)).strip()))
            self._href = None


JOB_URL = re.compile(r"(indeed\.com/(rc/clk|viewjob|pagead)|dice\.com/job-detail|ziprecruiter\.com/(k/|jobs/|c/)|"
                     r"theladders\.com/job|builtin\.com/job|wellfound\.com/jobs|themuse\.com/jobs|glassdoor\.com/job)", re.I)


def parse_generic_html(htmltext, source):
    """Fallback: job-looking links; the link text is the title. Company/location are unknown, so
    these land flagged for review with a lower score."""
    p = _Links(); p.feed(htmltext)
    out, seen = [], set()
    for href, txt in p.links:
        if JOB_URL.search(href) and 8 <= len(txt) <= 120 and href not in seen:
            seen.add(href)
            out.append({"id": f"em_{source}_" + re.sub(r"\W+", "", href)[-28:], "title": txt, "company": f"({source})",
                        "location": "", "url": href, "source": source})
    return out


def parse_message(sender, subject, text, htmltext):
    s = sender.lower()
    if "linkedin.com" in s:
        return parse_linkedin(text or html.unescape(re.sub(r"<[^>]+>", "\n", htmltext or "")))
    if "hackajob" in s:
        return parse_hackajob(text or "", subject)
    src = next((d.split(".")[0] for d in SENDER_DOMAINS if d in s), "email")
    return parse_generic_html(htmltext or "", src)


# ------------------------------------------------------------------ Gmail
def _walk(payload, want):
    if payload.get("mimeType") == want and payload.get("body", {}).get("data"):
        return base64.urlsafe_b64decode(payload["body"]["data"] + "===").decode("utf-8", "replace")
    for part in payload.get("parts", []) or []:
        r = _walk(part, want)
        if r:
            return r
    return ""


def fetch_alerts(days):
    import gmail_tracker as gt  # reuse the OAuth set-up you already did
    svc = gt.get_service()
    q = "newer_than:%dd from:(%s)" % (days, " OR ".join(SENDER_DOMAINS))
    ids = gt.list_message_ids(svc, q)
    print(f"Gmail: {len(ids)} alert emails in the last {days} day(s)")
    msgs = []
    for i, mid in enumerate(ids):
        for attempt in range(4):
            try:
                m = svc.users().messages().get(userId="me", id=mid, format="full").execute()
                break
            except Exception as e:  # quota / transient: back off and retry
                if attempt == 3:
                    print("  skip", mid, type(e).__name__); m = None
                time.sleep(2 ** attempt)
        if not m:
            continue
        h = {x["name"].lower(): x["value"] for x in m["payload"].get("headers", [])}
        try:
            when = parsedate_to_datetime(h.get("date", "")).astimezone(timezone.utc).strftime("%Y-%m-%d")
        except Exception:
            when = ""
        msgs.append({"sender": h.get("from", ""), "subject": h.get("subject", ""), "date": when,
                     "text": _walk(m["payload"], "text/plain"), "html": _walk(m["payload"], "text/html")})
        time.sleep(0.15)
    return msgs


# ------------------------------------------------------------------ main
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", default=str(HERE / "jobs.db"))
    ap.add_argument("--profile", default=str(HERE / "match_profile.json"))
    ap.add_argument("--track", default="Core")
    ap.add_argument("--days", type=int, default=3)
    ap.add_argument("--min-score", type=int, default=65, help="skip matches below this score (default 65; alerts carry no job description, so lower it if too few come through)")
    ap.add_argument("--execute", action="store_true")
    ap.add_argument("--report")
    a = ap.parse_args(argv)

    import json
    prof = json.loads(Path(a.profile).read_text(encoding="utf-8"))
    msgs = fetch_alerts(a.days)

    found = []
    for m in msgs:
        for j in parse_message(m["sender"], m["subject"], m["text"], m["html"]):
            j.update({"description": "", "salary": "", "posted": m["date"], "remote_flag": "remote" in j["location"].lower()})
            found.append(j)

    conn = sqlite3.connect(a.db); conn.execute("PRAGMA foreign_keys = ON")
    ids, ct = ad.existing_keys(conn)
    why, picked, batch = {}, [], set()
    for j in found:
        key = (j["company"].strip().lower(), j["title"].strip().lower())
        if j["id"] in ids or key in ct or j["id"] in batch:
            why["already tracked"] = why.get("already tracked", 0) + 1; continue
        ev = ad.evaluate(j, prof, lenient=True)
        if not ev["keep"]:
            why[ev["why"]] = why.get(ev["why"], 0) + 1; continue
        if ev["score"] < a.min_score:
            why["low score"] = why.get("low score", 0) + 1; continue
        picked.append((j, ev)); batch.add(j["id"]); ct.add(key)
    picked.sort(key=lambda p: -p[1]["score"])

    print(f"Parsed {len(found)} job links. Skipped: " + (", ".join(f"{v} {k}" for k, v in why.items()) or "none"))
    print(f"New matches: {len(picked)}   Mode: {'EXECUTE' if a.execute else 'DRY RUN (add --execute to save)'}\n")
    for j, ev in picked[:30]:
        print(f"  {ev['score']:>3}  {j['company'][:22]:<22} {j['title'][:50]:<50} {ev['loc_class']:<7} {ev['resume']:<9} {j['source']}")
    if a.report:
        with open(a.report, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f); w.writerow(["score", "company", "title", "location", "class", "resume", "source", "url"])
            for j, ev in picked:
                w.writerow([ev["score"], j["company"], j["title"], j["location"], ev["loc_class"], ev["resume"], j["source"], j["url"]])
        print("\nReport written:", a.report)
    if a.execute and picked:
        sid = ad.save(conn, picked, a.track)
        print(f"\nSaved {len(picked)} listings under track '{a.track}' (search #{sid}).")
    conn.close()


if __name__ == "__main__":
    sys.exit(main())
