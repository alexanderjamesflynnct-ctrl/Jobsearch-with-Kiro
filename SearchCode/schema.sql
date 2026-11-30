-- Empty jobs.db schema (no personal data). Generated 2026-11-02 from the live schema + the 'tracks' migration.
-- Used by create_empty_jobs_db.py. Safe to commit.

CREATE TABLE code_files (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    file_path  TEXT    NOT NULL,
    file_type  TEXT    NOT NULL,
    line_count INTEGER NOT NULL DEFAULT 0,
    scanned_at TEXT    NOT NULL
);

CREATE TABLE code_stats (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    file_type  TEXT    NOT NULL,
    file_count INTEGER NOT NULL DEFAULT 0,
    line_count INTEGER NOT NULL DEFAULT 0,
    scanned_at TEXT    NOT NULL
);

CREATE TABLE contacts (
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

CREATE TABLE email_messages (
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
, review_status TEXT NOT NULL DEFAULT 'pending');

CREATE TABLE interview_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    kanban_id   INTEGER REFERENCES kanban_jobs(id),
    company     TEXT,
    title       TEXT,
    kind        TEXT NOT NULL DEFAULT 'employer',   -- 'recruiter' or 'employer'
    occurred_at TEXT,
    notes       TEXT,
    created_at  TEXT NOT NULL
);

CREATE TABLE job_links (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    url          TEXT    NOT NULL UNIQUE,
    source       TEXT    NOT NULL DEFAULT 'unknown',
    added_at     TEXT    NOT NULL,
    processed    INTEGER NOT NULL DEFAULT 0,
    processed_at TEXT
, error_message TEXT);

CREATE TABLE job_listings (
                id          TEXT    PRIMARY KEY,
                search_id   INTEGER NOT NULL REFERENCES searches(id),
                searched_at TEXT    NOT NULL,
                date_posted TEXT,
                country     TEXT,
                title       TEXT,
                company     TEXT,
                location    TEXT,
                job_type    TEXT,
                salary      TEXT,
                salary_min  INTEGER,
                salary_max  INTEGER,
                url         TEXT,
                description TEXT
            , city TEXT, state TEXT, source TEXT, is_remote TEXT);

CREATE TABLE job_timers (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    kanban_id        INTEGER NOT NULL REFERENCES kanban_jobs(id),
    duration_seconds INTEGER NOT NULL,
    created_at       TEXT    NOT NULL
);

CREATE TABLE kanban_history (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    kanban_id   INTEGER NOT NULL REFERENCES kanban_jobs(id),
    from_status TEXT,
    to_status   TEXT    NOT NULL,
    changed_at  TEXT    NOT NULL
);

CREATE TABLE kanban_jobs (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    job_listing_id TEXT    NOT NULL UNIQUE REFERENCES job_listings(id),
    status         TEXT    NOT NULL DEFAULT 'Searched/Found',
    notes          TEXT,
    updated_at     TEXT    NOT NULL
, is_active INTEGER NOT NULL DEFAULT 0, fail_type TEXT, track TEXT NOT NULL DEFAULT 'Core', resume_version TEXT, match_score INTEGER);

CREATE TABLE kanban_notes (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    kanban_id  INTEGER NOT NULL REFERENCES kanban_jobs(id),
    note       TEXT    NOT NULL,
    created_at TEXT    NOT NULL
);

CREATE TABLE outreach (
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

CREATE TABLE prompts_log (
        id       INTEGER PRIMARY KEY AUTOINCREMENT,
        sequence INTEGER NOT NULL,
        date     TEXT    NOT NULL,
        prompt   TEXT    NOT NULL,
        category TEXT    NOT NULL DEFAULT '',
        response TEXT    NOT NULL DEFAULT ''
    );

CREATE TABLE searches (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                searched_at TEXT    NOT NULL,
                keywords    TEXT    NOT NULL,
                location    TEXT    NOT NULL DEFAULT '',
                country     TEXT
            , track TEXT NOT NULL DEFAULT 'Core');

CREATE TABLE settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE tracks (
    name        TEXT PRIMARY KEY,
    description TEXT,
    sort_order  INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE useful_links (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    description TEXT    NOT NULL,
    url         TEXT    NOT NULL,
    added_at    TEXT    NOT NULL
);

CREATE INDEX idx_contacts_company        ON contacts(company);

CREATE INDEX idx_contacts_email          ON contacts(email);

CREATE INDEX idx_contacts_job_listing_id ON contacts(job_listing_id);

CREATE INDEX idx_email_classification ON email_messages(classification);

CREATE INDEX idx_email_matched_job    ON email_messages(matched_job_id);

CREATE INDEX idx_email_received_at     ON email_messages(received_at);

CREATE INDEX idx_email_review_status ON email_messages(review_status);

CREATE INDEX idx_history_kanban_id ON kanban_history(kanban_id);

CREATE INDEX idx_kanban_status ON kanban_jobs(status);

CREATE INDEX idx_kanban_track ON kanban_jobs(track);

CREATE INDEX idx_listings_date_posted
                ON job_listings(date_posted);

CREATE INDEX idx_listings_search_id
                ON job_listings(search_id);

CREATE INDEX idx_notes_kanban_id ON kanban_notes(kanban_id);

CREATE INDEX idx_outreach_contact_id     ON outreach(contact_id);

CREATE INDEX idx_outreach_job_listing_id ON outreach(job_listing_id);

CREATE INDEX idx_outreach_status         ON outreach(status);

CREATE INDEX idx_timers_kanban_id ON job_timers(kanban_id);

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

-- Default tracks (not personal data)
INSERT OR IGNORE INTO tracks (name, description, sort_order) VALUES
 ('Core',     'Primary career search: Developer, Architect, Manager, Director, VP roles', 1),
 ('Security', 'Security officer roles; anything overlapping Security and Drone goes here', 2),
 ('General',  'Non-security, non-IT jobs (e.g. retail)', 3),
 ('Drone',    'Drone-only roles with no security overlap', 4);

-- Skipped can never overlap Applied: a card that is, or ever was, applied to cannot be Skipped.
CREATE TRIGGER IF NOT EXISTS trg_kanban_skipped_never_applied
BEFORE UPDATE OF status ON kanban_jobs
WHEN NEW.status = 'Skipped'
 AND (OLD.status IN ('Applied', 'Interviewed', 'Accepted Job')
      OR EXISTS (SELECT 1 FROM kanban_history h WHERE h.kanban_id = NEW.id AND h.to_status = 'Applied'))
BEGIN
    SELECT RAISE(ABORT, 'A card that was applied to cannot be Skipped');
END;
