using Microsoft.Data.Sqlite;
using Microsoft.Extensions.Configuration;
using System.IO;
using JobSearchAPI.Maintenance;

namespace JobSearchAPI.Data;

public class JobSearchDatabase
{
    private readonly string _connectionString;
    private readonly DbMaintenanceState _maintenance;

    public string DbPath { get; }

    /// <summary>
    /// Resolves the jobs.db path. Precedence:
    ///   1. Database:JobsDbPath from configuration (absolute path), if set.
    ///   2. Walk up from the app base directory to find a SearchCode/jobs.db.
    ///   3. Fall back to the legacy ../../SearchCode/jobs.db relative to the working dir.
    /// The path is no longer hardcoded, and no longer depends on the exact working directory.
    /// </summary>
    public JobSearchDatabase(IConfiguration configuration, DbMaintenanceState maintenance)
    {
        _maintenance = maintenance;
        var dbPath = ResolveDbPath(configuration);
        DbPath = dbPath;
        Console.WriteLine($"🔍 USING DATABASE AT: {dbPath}");
        // Foreign Keys=True makes ON DELETE CASCADE (job_descriptions) and FK checks hold on every connection.
        _connectionString = $"Data Source={dbPath};Foreign Keys=True";
    }

    internal static string ResolveDbPath(IConfiguration configuration)
    {
        // 1. Explicit configured path wins.
        var configured = configuration?["Database:JobsDbPath"];
        if (!string.IsNullOrWhiteSpace(configured))
        {
            return Path.GetFullPath(configured);
        }

        // 2. Walk up from the app base directory looking for SearchCode/jobs.db.
        var dir = new DirectoryInfo(AppContext.BaseDirectory);
        while (dir is not null)
        {
            var candidate = Path.Combine(dir.FullName, "SearchCode", "jobs.db");
            if (File.Exists(candidate))
            {
                return candidate;
            }
            dir = dir.Parent;
        }

        // 3. Legacy fallback (previous behavior).
        return Path.GetFullPath(
            Path.Combine(Directory.GetCurrentDirectory(), "..", "..", "SearchCode", "jobs.db"));
    }

    /// <summary>
    /// Creates a new connection to the SQLite database.
    /// Used by Controllers to perform Dapper or ADO.NET operations.
    /// </summary>
    public SqliteConnection CreateConnection()
    {
        _maintenance.ThrowIfDown();   // single choke point: no read/write while the flag is set
        return new SqliteConnection(_connectionString);
    }

    /// <summary>For the maintenance service only: bypasses the maintenance flag.</summary>
    public SqliteConnection CreateMaintenanceConnection() => new(_connectionString);

    /// <summary>Exact command that migrates a pre-split database (run from the JS folder, app stopped).</summary>
    public const string MigrationCommand = @"python SearchCode\migrations\20261124_split_job_descriptions.py --apply";

    /// <summary>
    /// An existing database that still has job_listings.description predates the job_descriptions split.
    /// Refuse to start rather than run against it and fail on every query.
    /// </summary>
    private void RequireSplitSchema(SqliteConnection connection)
    {
        using var info = connection.CreateCommand();
        info.CommandText = "PRAGMA table_info(job_listings)";
        using var reader = info.ExecuteReader();
        while (reader.Read())
        {
            if (!string.Equals(reader.GetString(1), "description", StringComparison.OrdinalIgnoreCase)) continue;
            var msg = $"[ERR-JOBS-001] RequireSplitSchema(db={DbPath}) - job_listings still has a 'description' column " +
                      $"(pre-split layout). Stop the app and scrapers, then run from the JS folder: {MigrationCommand}";
            Console.Error.WriteLine(msg);
            throw new InvalidOperationException(msg);
        }
    }

    /// <summary>
    /// Runs on application startup to ensure the schema is ready.
    /// </summary>
    public void Initialize()
    {
        if (_maintenance.IsDown()) { Console.WriteLine("⚠ DB flagged down for maintenance; skipping schema init."); return; }
        using var connection = CreateConnection();
        connection.Open();
        RequireSplitSchema(connection);
        using var cmd = connection.CreateCommand();

        cmd.CommandText = @"
            -- 1. Searches Table
            CREATE TABLE IF NOT EXISTS searches (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                searched_at TEXT    NOT NULL,
                keywords    TEXT    NOT NULL,
                location    TEXT    NOT NULL DEFAULT '',
                country     TEXT,
                track       TEXT    NOT NULL DEFAULT 'Core'
            );

            -- 2. Job Listings Table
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

            -- 2b. Job Descriptions Table (large text split out of job_listings; read via JOIN on demand)
            CREATE TABLE IF NOT EXISTS job_descriptions (
                job_id      TEXT PRIMARY KEY REFERENCES job_listings(id) ON DELETE CASCADE,
                description TEXT NOT NULL
            );

            -- 3. Job Links Table
            CREATE TABLE IF NOT EXISTS job_links (
                id            INTEGER PRIMARY KEY AUTOINCREMENT,
                url           TEXT    NOT NULL UNIQUE,
                source        TEXT    NOT NULL DEFAULT 'unknown',
                added_at      TEXT    NOT NULL,
                processed     INTEGER NOT NULL DEFAULT 0,
                processed_at  TEXT,
                error_message TEXT
            );

            -- 4. Kanban Jobs Table
            CREATE TABLE IF NOT EXISTS kanban_jobs (
                id             INTEGER PRIMARY KEY AUTOINCREMENT,
                job_listing_id TEXT    NOT NULL UNIQUE REFERENCES job_listings(id),
                status         TEXT    NOT NULL DEFAULT 'Searched/Found',
                notes          TEXT,
                is_active      INTEGER NOT NULL DEFAULT 0,
                fail_type      TEXT,
                updated_at     TEXT    NOT NULL,
                track          TEXT    NOT NULL DEFAULT 'Core',
                resume_version TEXT,
                match_score    INTEGER
            );
            CREATE INDEX IF NOT EXISTS idx_kanban_status ON kanban_jobs(status);
            CREATE INDEX IF NOT EXISTS idx_kanban_track  ON kanban_jobs(track);

            -- 5. Kanban History Table
            CREATE TABLE IF NOT EXISTS kanban_history (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                kanban_id   INTEGER NOT NULL REFERENCES kanban_jobs(id),
                from_status TEXT,
                to_status   TEXT    NOT NULL,
                changed_at  TEXT    NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_history_kanban_id ON kanban_history(kanban_id);

            -- 6. Kanban Notes Table
            CREATE TABLE IF NOT EXISTS kanban_notes (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                kanban_id  INTEGER NOT NULL REFERENCES kanban_jobs(id),
                note       TEXT    NOT NULL,
                created_at TEXT    NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_notes_kanban_id ON kanban_notes(kanban_id);

            -- 7. Settings Table
            CREATE TABLE IF NOT EXISTS settings (
                key   TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            INSERT OR IGNORE INTO settings (key, value) VALUES ('timezone', 'America/New_York');
            INSERT OR IGNORE INTO settings (key, value) VALUES ('search_keywords', 'Director of Software Engineering');

            -- 8. Prompts Log
            CREATE TABLE IF NOT EXISTS prompts_log (
                id       INTEGER PRIMARY KEY AUTOINCREMENT,
                sequence INTEGER NOT NULL,
                date     TEXT    NOT NULL,
                prompt   TEXT    NOT NULL,
                category TEXT    NOT NULL DEFAULT '',
                response TEXT    NOT NULL DEFAULT ''
            );

            -- 9. Code Stats Table
            CREATE TABLE IF NOT EXISTS code_stats (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                file_type  TEXT    NOT NULL,
                file_count INTEGER NOT NULL DEFAULT 0,
                line_count INTEGER NOT NULL DEFAULT 0,
                scanned_at TEXT    NOT NULL
            );

            -- 10. Job Timers Table
            CREATE TABLE IF NOT EXISTS job_timers (
                id               INTEGER PRIMARY KEY AUTOINCREMENT,
                kanban_id        INTEGER NOT NULL REFERENCES kanban_jobs(id),
                duration_seconds INTEGER NOT NULL,
                created_at       TEXT    NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_timers_kanban_id ON job_timers(kanban_id);

            -- 11. Useful Links Table
            CREATE TABLE IF NOT EXISTS useful_links (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                description TEXT    NOT NULL,
                url         TEXT    NOT NULL,
                added_at    TEXT    NOT NULL
            );

            -- 12. Code Files Table
            CREATE TABLE IF NOT EXISTS code_files (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                file_path  TEXT    NOT NULL,
                file_type  TEXT    NOT NULL,
                line_count INTEGER NOT NULL DEFAULT 0,
                scanned_at TEXT    NOT NULL
            );

            -- 13. Interview Log Table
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

            -- 14. Tracks Table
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

            -- 15. Mini-CRM: contacts / outreach / email_messages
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
                review_status      TEXT    NOT NULL DEFAULT 'pending',
                ingested_at        TEXT    NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_email_classification ON email_messages(classification);
            CREATE INDEX IF NOT EXISTS idx_email_review_status  ON email_messages(review_status);
            CREATE INDEX IF NOT EXISTS idx_email_matched_job    ON email_messages(matched_job_id);
            CREATE INDEX IF NOT EXISTS idx_email_received_at    ON email_messages(received_at);

            -- 16. CRM tracker view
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

            -- 17. Skipped can never overlap Applied
            CREATE TRIGGER IF NOT EXISTS trg_kanban_skipped_never_applied
            BEFORE UPDATE OF status ON kanban_jobs
            WHEN NEW.status = 'Skipped'
             AND (OLD.status IN ('Applied', 'Interviewed', 'Accepted Job')
                  OR EXISTS (SELECT 1 FROM kanban_history h WHERE h.kanban_id = NEW.id AND h.to_status = 'Applied'))
            BEGIN
                SELECT RAISE(ABORT, 'A card that was applied to cannot be Skipped');
            END;
        ";

        cmd.ExecuteNonQuery();
    }
}