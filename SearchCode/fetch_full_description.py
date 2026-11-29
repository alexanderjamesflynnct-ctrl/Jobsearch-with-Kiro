"""
Fetch the FULL LinkedIn job description for any job (id or URL).

The app's importer (linkedin_import.py) intentionally truncates descriptions to
300 chars. This tool fetches the complete description via LinkedIn's guest job
posting API — the same endpoint the importer uses — with no truncation.

By default it prints the description. With --update-db it writes the full text
into job_descriptions (upsert by job id) for that job (matched by the li_<id> primary key),
which is safe because the CRM/tracker benefit from the full text.

Run:
    cd c:\\users\\lex\\source\\kiro\\jobsearch\\SearchCode
    python fetch_full_description.py https://www.linkedin.com/jobs/view/4454535360/
    python fetch_full_description.py 4454535360
    python fetch_full_description.py 4454535360 --update-db
    python fetch_full_description.py 4454535360 --out desc.txt
"""
import argparse
import re
import sqlite3
import sys
import urllib3
from pathlib import Path

import requests
from bs4 import BeautifulSoup

# TLS verification is deliberately OFF (verify=False below) in this local-only script. Norton
# security software on this machine intercepts HTTPS and breaks certificate verification;
# nothing tried (including certifi / CA bundles) works locally, so the warning is suppressed too.
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

DB_PATH = Path(__file__).parent / "jobs.db"
GUEST_API = "https://www.linkedin.com/jobs-guest/jobs/api/jobPosting/{id}"
USER_AGENT = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36")


def extract_job_id(id_or_url: str) -> str | None:
    """Accept a bare numeric id, an li_<id>, or a LinkedIn /jobs/view/ URL."""
    s = id_or_url.strip()
    if s.isdigit():
        return s
    if s.startswith("li_") and s[3:].isdigit():
        return s[3:]
    m = re.search(r"/jobs/view/(?:[^/?]+-)?(\d+)", s)
    return m.group(1) if m else None


def _text(el) -> str:
    return re.sub(r"\s+", " ", el.get_text(" ", strip=True)).strip() if el else ""


def fetch_description(job_id: str) -> tuple[str, str, list[str]]:
    """Return (title, full_description, criteria[]) for a LinkedIn job id."""
    # verify=False: Norton intercepts HTTPS on this machine (see note at top of file).
    resp = requests.get(
        GUEST_API.format(id=job_id),
        headers={"User-Agent": USER_AGENT, "Accept": "text/html,application/xhtml+xml"},
        timeout=(10, 30), verify=False,
    )
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "lxml")

    title = _text(soup.select_one("h2.top-card-layout__title") or soup.select_one("h1"))
    desc_el = (soup.select_one(".description__text")
               or soup.select_one('[class*="show-more-less-html"]'))
    full = ""
    if desc_el:
        full = re.sub(r"\n{3,}", "\n\n", desc_el.get_text("\n", strip=True))

    criteria = []
    for el in soup.select(".description__job-criteria-item"):
        label = _text(el.select_one(".description__job-criteria-subheader"))
        value = _text(el.select_one(".description__job-criteria-text"))
        if label or value:
            criteria.append(f"{label}: {value}")

    return title, full, criteria


def update_db(job_id: str, full: str) -> bool:
    """Upsert the full description into job_descriptions for li_<id>. Returns True if the listing exists."""
    listing_id = f"li_{job_id}"
    conn = sqlite3.connect(DB_PATH)
    try:
        if conn.execute("SELECT 1 FROM job_listings WHERE id = ?", (listing_id,)).fetchone() is None:
            return False
        conn.execute(
            "INSERT INTO job_descriptions (job_id, description) VALUES (?, ?) "
            "ON CONFLICT(job_id) DO UPDATE SET description = excluded.description",
            (listing_id, full),
        )
        conn.commit()
        return True
    finally:
        conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Fetch the full (untruncated) LinkedIn job description.")
    parser.add_argument("job", help="LinkedIn job id, li_<id>, or /jobs/view/ URL")
    parser.add_argument("--update-db", action="store_true",
                        help="Write the full description into job_descriptions")
    parser.add_argument("--out", metavar="FILE", help="Also write the full text to a file")
    args = parser.parse_args()

    job_id = extract_job_id(args.job)
    if not job_id:
        print(f"ERROR: could not parse a LinkedIn job id from '{args.job}'", file=sys.stderr)
        sys.exit(1)

    try:
        title, full, criteria = fetch_description(job_id)
    except requests.RequestException as e:
        print(f"ERROR: fetch failed for job {job_id}: {e}", file=sys.stderr)
        sys.exit(1)

    print(f"Job id:      li_{job_id}")
    print(f"Title:       {title or '(none)'}")
    print(f"Criteria:    {' | '.join(criteria) if criteria else '(none)'}")
    print(f"Desc length: {len(full)} chars")

    if args.out:
        Path(args.out).write_text(full, encoding="utf-8")
        print(f"Wrote description to {args.out}")

    if args.update_db:
        if not full:
            print("Skipping DB update: empty description.", file=sys.stderr)
        elif update_db(job_id, full):
            print(f"Updated job_descriptions for li_{job_id}.")
        else:
            print(f"No job_listings row found for li_{job_id} (not updated).", file=sys.stderr)

    if not args.out and not args.update_db:
        print("\n--- DESCRIPTION ---\n")
        print(full)


if __name__ == "__main__":
    main()
