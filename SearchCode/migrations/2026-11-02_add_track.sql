-- Additive only: no drops, no deletes. Run ONCE (ALTER ... ADD COLUMN fails if repeated).
BEGIN;
ALTER TABLE kanban_jobs ADD COLUMN track TEXT NOT NULL DEFAULT 'Core';
ALTER TABLE kanban_jobs ADD COLUMN resume_version TEXT;
ALTER TABLE kanban_jobs ADD COLUMN match_score INTEGER;
ALTER TABLE searches    ADD COLUMN track TEXT NOT NULL DEFAULT 'Core';
CREATE INDEX IF NOT EXISTS idx_kanban_track ON kanban_jobs(track);

CREATE TABLE IF NOT EXISTS tracks (
    name        TEXT PRIMARY KEY,
    description TEXT,
    sort_order  INTEGER NOT NULL DEFAULT 0
);
INSERT OR IGNORE INTO tracks (name, description, sort_order) VALUES
 ('Core',     'Primary career search: Developer, Architect, Manager, Director, VP roles', 1),
 ('Security', 'Security officer roles; anything overlapping Security and Drone goes here',  2),
 ('General',  'Non-security, non-IT jobs (e.g. retail)',                                   3),
 ('Drone',    'Drone-only roles with no security overlap',                                 4);

CREATE TABLE IF NOT EXISTS interview_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    kanban_id   INTEGER REFERENCES kanban_jobs(id),
    company     TEXT,
    title       TEXT,
    kind        TEXT NOT NULL DEFAULT 'employer',   -- 'recruiter' or 'employer'
    occurred_at TEXT,
    notes       TEXT,
    created_at  TEXT NOT NULL
);
COMMIT;
