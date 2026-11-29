"""
NextLevel outreach tracker report.

Prints a summary of the CRM outreach campaign from jobs.db:
  - Per-company / per-job: contacts, their outreach channels and statuses.
  - A totals summary (contacts, touches, and a breakdown by outreach status).

Reads the v_crm_tracker view (run add_crm_tracker_view.py first) if present,
otherwise falls back to querying the base tables directly.

Run:
    cd c:\\users\\lex\\source\\kiro\\jobsearch\\SearchCode
    python crm_tracker_report.py
"""
import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).parent / "jobs.db"


def view_exists(conn: sqlite3.Connection) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='view' AND name='v_crm_tracker'"
    ).fetchone()
    return row is not None


def main() -> None:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        if view_exists(conn):
            rows = conn.execute(
                "SELECT company, title, kanban_status, contact_id, contact_name, contact_role, "
                "connection_hook, channel, outreach_status, sent_at, response_at FROM v_crm_tracker"
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT j.company, j.title, j.id AS job_listing_id, k.status AS kanban_status,
                       c.id AS contact_id, c.full_name AS contact_name, c.role AS contact_role,
                       c.connection_hook, o.channel, o.status AS outreach_status,
                       o.sent_at, o.response_at
                FROM contacts c
                JOIN job_listings j ON j.id = c.job_listing_id
                LEFT JOIN kanban_jobs k ON k.job_listing_id = j.id
                LEFT JOIN outreach o ON o.contact_id = c.id
                ORDER BY j.company, c.full_name
                """
            ).fetchall()

        if not rows:
            print("No CRM contacts yet. Add contacts via the Kanban card panel or seed script.")
            return

        # Group by job for display.
        current_job = None
        current_contact = None
        status_counts: dict[str, int] = {}
        contact_ids = set()
        touch_count = 0

        for r in rows:
            job_key = (r["company"], r["title"])
            if job_key != current_job:
                current_job = job_key
                current_contact = None
                status = r["kanban_status"] or "?"
                print(f"\n=== {r['company']} — {r['title']}  [{status}] ===")

            if r["contact_name"] != current_contact:
                current_contact = r["contact_name"]
                hook = f"  ({r['connection_hook']})" if r["connection_hook"] else ""
                print(f"  • {r['contact_name']} [{r['contact_role'] or '?'}]{hook}")
                contact_ids.add(r["contact_id"] if "contact_id" in r.keys() else r["contact_name"])

            if r["channel"]:
                touch_count += 1
                st = r["outreach_status"] or "?"
                status_counts[st] = status_counts.get(st, 0) + 1
                when = ""
                if r["sent_at"]:
                    when += f" sent={r['sent_at'][:10]}"
                if r["response_at"]:
                    when += f" resp={r['response_at'][:10]}"
                print(f"      - {r['channel']}: {st}{when}")
            else:
                print("      - (no outreach logged yet)")

        # Summary.
        print("\n" + "=" * 50)
        print(f"Contacts: {len(contact_ids)} | Outreach touches: {touch_count}")
        if status_counts:
            breakdown = ", ".join(f"{k}={v}" for k, v in sorted(status_counts.items()))
            print(f"By status: {breakdown}")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
