"""
Migration: add the mini-CRM tables (contacts, outreach, email_messages) to jobs.db.

Idempotent — safe to run multiple times (CREATE TABLE IF NOT EXISTS). Matches the
existing add_*_column.py migration pattern used in this app.

Run:
    cd c:\\users\\lex\\source\\kiro\\jobsearch\\SearchCode
    python add_crm_tables.py
"""
import sqlite3
from pathlib import Path

DDL = """
CREATE TABLE IF NOT EXISTS contacts (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    full_name       TEXT    NOT NULL,
    first_name      TEXT,
    last_name       TEXT,
    title           TEXT,
    company         TEXT,
    job_listing_id  TEXT    REFERENCES job_listings(id),
    role            TEXT,
    linkedin_url    TEXT,
    email           TEXT,
    phone           TEXT,
    location        TEXT,
    source          TEXT,
    connection_hook TEXT,
    notes           TEXT,
    created_at      TEXT    NOT NULL,
    updated_at      TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_contacts_company        ON contacts(company);
CREATE INDEX IF NOT EXISTS idx_contacts_job_listing_id ON contacts(job_listing_id);
CREATE INDEX IF NOT EXISTS idx_contacts_email          ON contacts(email);

CREATE TABLE IF NOT EXISTS outreach (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    contact_id      INTEGER NOT NULL REFERENCES contacts(id),
    job_listing_id  TEXT    REFERENCES job_listings(id),
    channel         TEXT    NOT NULL,
    direction       TEXT    NOT NULL DEFAULT 'outbound',
    status          TEXT    NOT NULL DEFAULT 'planned',
    subject         TEXT,
    body            TEXT,
    sent_at         TEXT,
    response_at     TEXT,
    created_at      TEXT    NOT NULL,
    updated_at      TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_outreach_contact_id     ON outreach(contact_id);
CREATE INDEX IF NOT EXISTS idx_outreach_job_listing_id ON outreach(job_listing_id);
CREATE INDEX IF NOT EXISTS idx_outreach_status         ON outreach(status);

CREATE TABLE IF NOT EXISTS email_messages (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    gmail_id           TEXT    NOT NULL UNIQUE,
    thread_id          TEXT,
    from_addr          TEXT,
    from_name          TEXT,
    to_addr            TEXT,
    subject            TEXT,
    snippet            TEXT,
    body_text          TEXT,
    received_at        TEXT,
    classification     TEXT,
    matched_job_id     TEXT    REFERENCES job_listings(id),
    matched_contact_id INTEGER REFERENCES contacts(id),
    applied_to_kanban  INTEGER NOT NULL DEFAULT 0,
    ingested_at        TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_email_classification ON email_messages(classification);
CREATE INDEX IF NOT EXISTS idx_email_matched_job    ON email_messages(matched_job_id);
CREATE INDEX IF NOT EXISTS idx_email_received_at     ON email_messages(received_at);
"""


def main() -> None:
    conn = sqlite3.connect(Path(__file__).parent / "jobs.db")
    try:
        before = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        conn.executescript(DDL)
        conn.commit()
        after = {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        created = sorted(after - before)
        if created:
            print("Created tables:", ", ".join(created))
        else:
            print("All CRM tables already existed — nothing to do.")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
