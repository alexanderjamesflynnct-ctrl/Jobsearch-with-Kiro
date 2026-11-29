"""
Migration: create the NextLevel outreach tracker view (v_crm_tracker) in jobs.db.

One row per (job, contact, outreach-touch), joined with the job's kanban status,
so the whole outreach campaign is visible in a single query. Contacts with no
outreach yet, and jobs with no contacts, still appear (LEFT JOINs).

Idempotent — DROP + CREATE VIEW. Safe to re-run. Matches the add_*_column.py pattern.

Run:
    cd c:\\users\\lex\\source\\kiro\\jobsearch\\SearchCode
    python add_crm_tracker_view.py
"""
import sqlite3
from pathlib import Path

VIEW_SQL = """
DROP VIEW IF EXISTS v_crm_tracker;
CREATE VIEW v_crm_tracker AS
SELECT
    j.id            AS job_listing_id,
    j.company       AS company,
    j.title         AS title,
    j.url           AS job_url,
    k.status        AS kanban_status,
    k.fail_type     AS fail_type,
    c.id            AS contact_id,
    c.full_name     AS contact_name,
    c.role          AS contact_role,
    c.connection_hook AS connection_hook,
    c.linkedin_url  AS contact_linkedin,
    o.id            AS outreach_id,
    o.channel       AS channel,
    o.status        AS outreach_status,
    o.sent_at       AS sent_at,
    o.response_at   AS response_at
FROM contacts c
JOIN job_listings j       ON j.id = c.job_listing_id
LEFT JOIN kanban_jobs k   ON k.job_listing_id = j.id
LEFT JOIN outreach o      ON o.contact_id = c.id
ORDER BY j.company, c.full_name, o.created_at;
"""


def main() -> None:
    conn = sqlite3.connect(Path(__file__).parent / "jobs.db")
    try:
        conn.executescript(VIEW_SQL)
        conn.commit()
        print("Created/updated view v_crm_tracker.")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
