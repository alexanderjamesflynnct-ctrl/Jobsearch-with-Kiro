"""
SQLite database layer for job search results.

Schema
------
searches
  id          INTEGER  PK  — unique search run
  searched_at TEXT         — ISO datetime the search was executed
  keywords    TEXT
  location    TEXT
  country     TEXT         — NULL means multi-country run

job_listings
  id              TEXT  PK  — Adzuna job ID (stable across searches)
  search_id       INTEGER   — FK → searches.id
  searched_at     TEXT      — copy from search for easy querying
  date_posted     TEXT      — date the job was posted (from API)
  country         TEXT
  title           TEXT
  company         TEXT
  location        TEXT
  job_type        TEXT
  salary          TEXT
  url             TEXT

job_descriptions   (1:0..1 with job_listings; the large text lives here so list queries stay fast)
  job_id          TEXT  PK  — FK → job_listings.id ON DELETE CASCADE
  description     TEXT  NOT NULL
"""

import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

DB_PATH = Path(__file__).parent / "jobs.db"


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


MIGRATION_CMD = r"python SearchCode\migrations\20261124_split_job_descriptions.py --apply"


def require_split_schema(conn: sqlite3.Connection) -> None:
    """Refuse to run against a DB that still has job_listings.description (pre-split layout)."""
    cols = [r[1] for r in conn.execute("PRAGMA table_info(job_listings)")]
    if "description" in cols:
        msg = (f"[ERR-JOBS-002] {DB_PATH} still has job_listings.description (pre-split layout). "
               f"Stop the app and scrapers, then run from the JS folder: {MIGRATION_CMD}")
        print(msg, file=sys.stderr)
        raise SystemExit(msg)


def init_db() -> None:
    """Create tables if they don't exist yet (new layout: descriptions live in job_descriptions)."""
    with _connect() as conn:
        require_split_schema(conn)
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS searches (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                searched_at TEXT    NOT NULL,
                keywords    TEXT    NOT NULL,
                location    TEXT    NOT NULL DEFAULT '',
                country     TEXT,
                track       TEXT    NOT NULL DEFAULT 'Core'
            );

            CREATE TABLE IF NOT EXISTS job_listings (
                id          TEXT    PRIMARY KEY,
                search_id   INTEGER NOT NULL REFERENCES searches(id),
                searched_at TEXT    NOT NULL,
                date_posted TEXT,
                country     TEXT,
                title       TEXT,
                company     TEXT,
                location    TEXT,
                city        TEXT,
                state       TEXT,
                job_type    TEXT,
                salary      TEXT,
                salary_min  INTEGER,
                salary_max  INTEGER,
                url         TEXT,
                source      TEXT,
                is_remote   TEXT
            );

            CREATE TABLE IF NOT EXISTS job_descriptions (
                job_id      TEXT PRIMARY KEY REFERENCES job_listings(id) ON DELETE CASCADE,
                description TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_listings_search_id
                ON job_listings(search_id);
            CREATE INDEX IF NOT EXISTS idx_listings_date_posted
                ON job_listings(date_posted);

            CREATE TABLE IF NOT EXISTS kanban_jobs (
                id             INTEGER PRIMARY KEY AUTOINCREMENT,
                job_listing_id TEXT    NOT NULL UNIQUE REFERENCES job_listings(id),
                status         TEXT    NOT NULL DEFAULT 'Searched/Found',
                notes          TEXT,
                updated_at     TEXT    NOT NULL,
                is_active      INTEGER NOT NULL DEFAULT 0,
                fail_type      TEXT,
                track          TEXT    NOT NULL DEFAULT 'Core',
                resume_version TEXT,
                match_score    INTEGER
            );
            CREATE INDEX IF NOT EXISTS idx_kanban_status ON kanban_jobs(status);
            CREATE INDEX IF NOT EXISTS idx_kanban_track  ON kanban_jobs(track);

            CREATE TABLE IF NOT EXISTS kanban_history (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                kanban_id   INTEGER NOT NULL REFERENCES kanban_jobs(id),
                from_status TEXT,
                to_status   TEXT    NOT NULL,
                changed_at  TEXT    NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_history_kanban_id ON kanban_history(kanban_id);

            CREATE TABLE IF NOT EXISTS kanban_notes (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                kanban_id  INTEGER NOT NULL REFERENCES kanban_jobs(id),
                note       TEXT    NOT NULL,
                created_at TEXT    NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_notes_kanban_id ON kanban_notes(kanban_id);

            CREATE TABLE IF NOT EXISTS job_timers (
                id               INTEGER PRIMARY KEY AUTOINCREMENT,
                kanban_id        INTEGER NOT NULL REFERENCES kanban_jobs(id),
                duration_seconds INTEGER NOT NULL,
                created_at       TEXT    NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_timers_kanban_id ON job_timers(kanban_id);

            CREATE TABLE IF NOT EXISTS interview_log (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                kanban_id   INTEGER REFERENCES kanban_jobs(id),
                company     TEXT,
                title       TEXT,
                kind        TEXT NOT NULL DEFAULT 'employer',
                occurred_at TEXT,
                notes       TEXT,
                created_at  TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS tracks (
                name        TEXT PRIMARY KEY,
                description TEXT,
                sort_order  INTEGER NOT NULL DEFAULT 0
            );
            INSERT OR IGNORE INTO tracks (name, description, sort_order) VALUES
                ('Core',     'Primary career search: Developer, Architect, Manager, Director, VP roles', 1),
                ('Security', 'Security officer roles; anything overlapping Security and Drone goes here', 2),
                ('General',  'Non-security, non-IT jobs (e.g. retail)', 3),
                ('Drone',    'Drone-only roles with no security overlap', 4);

            CREATE TABLE IF NOT EXISTS settings (
                key   TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS prompts_log (
                id       INTEGER PRIMARY KEY AUTOINCREMENT,
                sequence INTEGER NOT NULL,
                date     TEXT    NOT NULL,
                prompt   TEXT    NOT NULL,
                category TEXT    NOT NULL DEFAULT '',
                response TEXT    NOT NULL DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS code_stats (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                file_type  TEXT    NOT NULL,
                file_count INTEGER NOT NULL DEFAULT 0,
                line_count INTEGER NOT NULL DEFAULT 0,
                scanned_at TEXT    NOT NULL
            );

            CREATE TABLE IF NOT EXISTS code_files (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                file_path  TEXT    NOT NULL,
                file_type  TEXT    NOT NULL,
                line_count INTEGER NOT NULL DEFAULT 0,
                scanned_at TEXT    NOT NULL
            );

            CREATE TABLE IF NOT EXISTS useful_links (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                description TEXT    NOT NULL,
                url         TEXT    NOT NULL,
                added_at    TEXT    NOT NULL
            );

            CREATE TABLE IF NOT EXISTS job_links (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                url           TEXT    NOT NULL UNIQUE,
                source        TEXT    NOT NULL DEFAULT 'unknown',
                added_at      TEXT    NOT NULL,
                processed     INTEGER NOT NULL DEFAULT 0,
                processed_at  TEXT,
                error_message TEXT
            );

            -- ── Mini-CRM (contacts / outreach / email tracking) ─────────────
            -- Contacts are anchored by company (durable) with an optional link
            -- to the specific job_listing they were sourced from.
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

            -- One row per outreach touch (connect note, InMail, email, call).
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

            -- Gmail-ingested messages. Stores every message (dedupe by gmail_id);
            -- matching to a job/contact is best-effort. Full body stored locally.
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
                review_status      TEXT    NOT NULL DEFAULT 'pending',
                ingested_at        TEXT    NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_email_classification ON email_messages(classification);
            CREATE INDEX IF NOT EXISTS idx_email_review_status  ON email_messages(review_status);
            CREATE INDEX IF NOT EXISTS idx_email_matched_job    ON email_messages(matched_job_id);
            CREATE INDEX IF NOT EXISTS idx_email_received_at     ON email_messages(received_at);

            CREATE VIEW IF NOT EXISTS v_crm_tracker AS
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
        """)


def save_search(keywords: str, location: str, country: str | None) -> tuple[int, str]:
    """
    Record a new search run.
    Returns (search_id, searched_at) so callers can tag each job with it.
    """
    searched_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    with _connect() as conn:
        cur = conn.execute(
            "INSERT INTO searches (searched_at, keywords, location, country) VALUES (?,?,?,?)",
            (searched_at, keywords, location, country),
        )
        return cur.lastrowid, searched_at


def upsert_description(conn: sqlite3.Connection, job_id: str, description: str | None) -> None:
    """Insert or replace the description text for a listing (no-op for empty text)."""
    if not description:
        return
    conn.execute(
        "INSERT INTO job_descriptions (job_id, description) VALUES (?, ?) "
        "ON CONFLICT(job_id) DO UPDATE SET description = excluded.description",
        (job_id, description),
    )


def save_jobs(jobs: list[dict], search_id: int, searched_at: str) -> tuple[int, int]:
    """
    Insert jobs into job_listings.
    Skips duplicates (same Adzuna job ID) — uses INSERT OR IGNORE so
    re-running the same search won't create duplicate rows.

    Returns (inserted, skipped) counts.
    """
    inserted = skipped = 0
    with _connect() as conn:
        for job in jobs:
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO job_listings
                    (id, search_id, searched_at, date_posted,
                     country, title, company, location, city, state,
                     job_type, salary, url, source, is_remote)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    job["adzuna_id"],
                    search_id,
                    searched_at,
                    job.get("posted") or None,
                    job.get("country"),
                    job.get("title"),
                    job.get("company"),
                    job.get("location"),
                    job.get("city"),
                    job.get("state"),
                    job.get("job_type"),
                    job.get("salary"),
                    job.get("url"),
                    job.get("source"),
                    job.get("is_remote") or None,
                ),
            )
            if cur.rowcount:
                inserted += 1
                if job.get("description"):
                    upsert_description(conn, job["adzuna_id"], job["description"])
                # Auto-create kanban card at "Searched/Found"
                conn.execute(
                    "INSERT OR IGNORE INTO kanban_jobs (job_listing_id, status, updated_at) VALUES (?,?,?)",
                    (job["adzuna_id"], "Searched/Found", searched_at),
                )
            else:
                skipped += 1

    return inserted, skipped


def query_jobs(
    keywords: str | None = None,
    country: str | None = None,
    since: str | None = None,
    limit: int = 50,
) -> list[sqlite3.Row]:
    """Simple query helper for reviewing stored results."""
    clauses = []
    params: list = []

    if keywords:
        clauses.append("(title LIKE ? OR EXISTS (SELECT 1 FROM job_descriptions d "
                       "WHERE d.job_id = job_listings.id AND d.description LIKE ?))")
        params += [f"%{keywords}%", f"%{keywords}%"]
    if country:
        clauses.append("country = ?")
        params.append(country)
    if since:
        clauses.append("searched_at >= ?")
        params.append(since)

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    # Standard #151: explicit columns, never SELECT *. description lives in job_descriptions and is
    # deliberately excluded (large); fetch it with get_description(job_id) when needed.
    sql = (
        "SELECT id, search_id, searched_at, date_posted, country, title, company, location, "
        "job_type, salary, url, city, state, source, is_remote, salary_min, salary_max "
        f"FROM job_listings {where} ORDER BY searched_at DESC, date_posted DESC LIMIT ?"
    )
    params.append(limit)

    with _connect() as conn:
        return conn.execute(sql, params).fetchall()


def get_description(job_id: str) -> str:
    """Full description text for one listing ('' if none)."""
    with _connect() as conn:
        row = conn.execute(
            "SELECT d.description FROM job_listings j "
            "LEFT JOIN job_descriptions d ON d.job_id = j.id WHERE j.id = ?", (job_id,)
        ).fetchone()
    return (row[0] or "") if row else ""


def save_contact(
    full_name: str,
    company: str | None,
    job_listing_id: str | None,
    role: str | None = None,
    linkedin_url: str | None = None,
    source: str = "linkedin_job",
) -> tuple[int, bool]:
    """
    Upsert a CRM contact captured at import time (e.g. the job poster/recruiter).

    Idempotent per (full_name, job_listing_id): if a contact with the same name
    already exists for this job, it is NOT duplicated — instead any missing
    linkedin_url is backfilled. Returns (contact_id, created).
    """
    if not full_name or not full_name.strip():
        return (0, False)
    full_name = full_name.strip()
    ts = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    with _connect() as conn:
        existing = conn.execute(
            "SELECT id, linkedin_url FROM contacts "
            "WHERE full_name = ? AND IFNULL(job_listing_id,'') = IFNULL(?,'')",
            (full_name, job_listing_id),
        ).fetchone()

        if existing:
            cid = existing["id"]
            # Backfill a linkedin_url if we now have one and it was missing.
            if linkedin_url and not existing["linkedin_url"]:
                conn.execute(
                    "UPDATE contacts SET linkedin_url = ?, updated_at = ? WHERE id = ?",
                    (linkedin_url, ts, cid),
                )
            return (cid, False)

        cur = conn.execute(
            """
            INSERT INTO contacts
                (full_name, company, job_listing_id, role, linkedin_url,
                 source, created_at, updated_at)
            VALUES (?,?,?,?,?,?,?,?)
            """,
            (full_name, company, job_listing_id, role, linkedin_url or None,
             source, ts, ts),
        )
        return (cur.lastrowid, True)
