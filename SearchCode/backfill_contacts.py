"""
One-off backfill: capture the LinkedIn job-poster (recruiter) as a CRM contact for
jobs already in the pipeline — retroactively doing what import now does automatically.

Targets jobs by kanban status (default: Applied). Only LinkedIn jobs (id LIKE 'li_%')
expose a poster via the public guest API; non-LinkedIn jobs are skipped.

Safe by design:
  - DRY-RUN by default; pass --apply to write contacts.
  - Idempotent: reuses db.save_contact (dedupes by name+job, backfills missing URL).
  - Skips jobs that already have a contact (fast, resumable re-runs) unless --recheck.
  - Polite delay between requests (default 2.5s) to avoid LinkedIn throttling.
  - Incremental: each contact is committed as it's found; a crash mid-run keeps prior work.

Run:
    cd d:\\Source\\GoogleAIStudio\\UTX2\\JS\\SearchCode
    python backfill_contacts.py                 # dry-run over Applied jobs
    python backfill_contacts.py --apply           # write contacts
    python backfill_contacts.py --status Interviewed --apply
    python backfill_contacts.py --limit 20 --apply
"""
import argparse
import random
import sqlite3
import sys
import time
from pathlib import Path

# Reuse the exact same parser + save logic the live importer uses.
from linkedin_import import fetch, parse_job
from db import save_contact

DB_PATH = Path(__file__).parent / "jobs.db"


def applied_linkedin_jobs(status: str, recheck: bool, limit: int | None):
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            """
            SELECT j.id, j.company, j.title, j.url
            FROM kanban_jobs k
            JOIN job_listings j ON j.id = k.job_listing_id
            WHERE k.status = ? AND j.id LIKE 'li_%'
            ORDER BY j.searched_at DESC
            """,
            (status,),
        ).fetchall()
    finally:
        conn.close()

    result = []
    for r in rows:
        if not recheck and _has_contact(r["id"]):
            continue
        result.append(dict(r))
    return result[:limit] if limit else result


def _has_contact(job_id: str) -> bool:
    conn = sqlite3.connect(DB_PATH)
    try:
        return conn.execute(
            "SELECT 1 FROM contacts WHERE job_listing_id = ?", (job_id,)
        ).fetchone() is not None
    finally:
        conn.close()


def canonical_url(job_id: str, url: str | None) -> str:
    num = job_id[3:] if job_id.startswith("li_") else job_id
    return f"https://www.linkedin.com/jobs/view/{num}/"


def main() -> None:
    parser = argparse.ArgumentParser(description="Backfill hiring contacts for pipeline jobs.")
    parser.add_argument("--status", default="Applied", help="Kanban status to target (default: Applied)")
    parser.add_argument("--apply", action="store_true", help="Write contacts (default: dry-run)")
    parser.add_argument("--recheck", action="store_true", help="Re-scan jobs that already have a contact")
    parser.add_argument("--limit", type=int, default=None, help="Only process the first N jobs")
    parser.add_argument("--delay", type=float, default=2.5, help="Base seconds between requests")
    args = parser.parse_args()

    jobs = applied_linkedin_jobs(args.status, args.recheck, args.limit)
    total = len(jobs)
    mode = "APPLY" if args.apply else "DRY-RUN"
    print(f"[{mode}] {total} LinkedIn '{args.status}' job(s) to scan "
          f"(skipping those with an existing contact{' — disabled' if args.recheck else ''}).\n")
    if total == 0:
        print("Nothing to do.")
        return

    found = created = failed = 0
    start = time.time()
    for i, job in enumerate(jobs, 1):
        url = canonical_url(job["id"], job["url"])
        elapsed = int(time.time() - start)
        print(f"[{i}/{total}] ({elapsed}s) {job['company'][:32]:32} | {job['id']}")

        try:
            html = fetch(url)
        except Exception as e:  # network hiccup on a single item must not kill the run
            print(f"    fetch error: {e}")
            failed += 1
            continue
        if not html:
            print("    no HTML (skipped)")
            failed += 1
            continue

        parsed = parse_job(html, url)
        contacts = parsed.get("contacts", [])
        if not contacts:
            print("    no poster exposed")
        for c in contacts:
            found += 1
            name = c.get("full_name", "")
            if args.apply:
                _cid, was_created = save_contact(
                    full_name=name,
                    company=job.get("company"),
                    job_listing_id=job["id"],
                    role=c.get("role"),
                    linkedin_url=c.get("linkedin_url"),
                    source="linkedin_backfill",
                )
                created += 1 if was_created else 0
                print(f"    {'+ added' if was_created else '= exists'}: {name} ({c.get('role')})")
            else:
                print(f"    would add: {name} ({c.get('role')}) {c.get('linkedin_url')}")

        # Politeness delay (skip after the last item).
        if i < total:
            time.sleep(args.delay + random.uniform(0, 1.0))

    print(f"\nDone [{mode}]: scanned {total}, posters found {found}, "
          f"contacts created {created}, failures {failed}.")
    if not args.apply and found:
        print("Re-run with --apply to write these contacts.")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nInterrupted — contacts written so far are preserved (committed incrementally).")
        sys.exit(1)
