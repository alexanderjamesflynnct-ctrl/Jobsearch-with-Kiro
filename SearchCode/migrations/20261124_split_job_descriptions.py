"""Split job_listings.description into job_descriptions (standards #151/#152).

Dry run by default. Use --apply to migrate. STOP the API and scrapers first.

    python SearchCode/migrations/20261124_split_job_descriptions.py --apply            (backs up first)
    python SearchCode/migrations/20261124_split_job_descriptions.py --apply --no-backup

What --apply does:
  0. Probe for the write lock (BEGIN IMMEDIATE). If the app/scrapers hold it, stop with ERR-JOBS-017
     before touching anything.
  1. Backup the DB with the sqlite backup API into SearchCode/db_backups/ (consistent even if a journal
     exists), then run integrity_check on the backup (ERR-JOBS-014 if it is bad).
  2. ONE transaction (BEGIN IMMEDIATE): create job_descriptions, copy every NON-EMPTY description
     (NULL and '' are not copied: "no row" means "no description"), verify row count / total text length /
     per-row equality over that same filtered set, ALTER TABLE ... DROP COLUMN description, then
     foreign_key_check + integrity_check. Any failure rolls the whole thing back; nothing is left half-done.
  3. VACUUM (outside the transaction) to reclaim the freed space. A VACUUM failure is only a warning:
     the migration itself is already committed and verified.

Idempotent: if the column is already gone and job_descriptions exists, it reports the child-table counts
and exits 0 without writing (and without taking a backup).

DROP COLUMN keeps every other column, index, view, trigger and foreign key untouched. Views/triggers that
mention "description" cannot be rewritten automatically, so the script refuses (before changing anything)
if it finds one.

Error ids: ERR-JOBS-010 db missing, 011 half-migrated, 012 view/trigger blocker, 013 old SQLite,
014 bad backup, 015 copy verify failed, 016 post-check failed, 017 database locked.
"""
import argparse, os, re, sqlite3, sys, time

DB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "jobs.db")
BUSY_TIMEOUT_S = 30
# The one definition of "has a description" used by the copy, the verification and the counts.
HAS_DESC = "description IS NOT NULL AND description <> ''"
DDL = """CREATE TABLE IF NOT EXISTS job_descriptions (
    job_id      TEXT PRIMARY KEY REFERENCES job_listings(id) ON DELETE CASCADE,
    description TEXT NOT NULL
)"""


def stats(c, sql):
    n, total = c.execute(sql).fetchone()
    return n, total or 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=DB)
    ap.add_argument("--apply", action="store_true", help="actually migrate (default is a dry run)")
    ap.add_argument("--no-backup", action="store_true", help="skip the pre-migration backup file")
    a = ap.parse_args()
    db = os.path.abspath(a.db)
    if not os.path.exists(db):
        sys.exit(f"ERR-JOBS-010 database not found: {db}")
    # timeout = busy_timeout: how long a locked database is waited for before giving up.
    c = sqlite3.connect(db, timeout=BUSY_TIMEOUT_S, isolation_level=None)  # explicit transaction control
    c.execute(f"PRAGMA busy_timeout={BUSY_TIMEOUT_S * 1000}")
    cols = [r[1] for r in c.execute("PRAGMA table_info(job_listings)")]
    tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if "description" not in cols:
        if "job_descriptions" in tables:
            n, t = stats(c, "SELECT COUNT(*), SUM(LENGTH(description)) FROM job_descriptions")
            print(f"{db}\nalready migrated (job_listings has no description; job_descriptions has {n} rows, "
                  f"{t} chars). Nothing to do.")
            return
        sys.exit("ERR-JOBS-011 job_listings has no description column but job_descriptions is missing. "
                 "Refusing to guess; restore from a pre_split backup or recreate the table manually.")
    src_n, src_total = stats(c, f"SELECT COUNT(*), SUM(LENGTH(description)) FROM job_listings WHERE {HAS_DESC}")
    print(f"{db}\nlistings with a non-empty description: {src_n}, chars: {src_total}, "
          f"db size: {os.path.getsize(db)/1e6:.1f} MB")
    blockers = [(n, t) for n, t, s in c.execute("SELECT name, type, sql FROM sqlite_master WHERE type IN ('view','trigger')")
                if s and re.search(r"\bdescription\b", s, re.I)]
    if blockers:
        sys.exit(f"ERR-JOBS-012 views/triggers mention 'description' and must be rewritten by hand first: {blockers}")
    if not a.apply:
        print("DRY RUN - no changes. Re-run with --apply (API/scrapers stopped).")
        return
    if tuple(int(x) for x in sqlite3.sqlite_version.split(".")[:2]) < (3, 35):
        sys.exit(f"ERR-JOBS-013 SQLite >= 3.35 needed for DROP COLUMN (have {sqlite3.sqlite_version})")

    # Step 0: is anything else writing? Fail now, before the backup, with a clear message.
    try:
        c.execute("BEGIN IMMEDIATE")
        c.execute("ROLLBACK")
    except sqlite3.OperationalError as e:
        sys.exit(f"ERR-JOBS-017 database is locked ({e}). Stop the app and scrapers, then run again. Nothing changed.")

    if not a.no_backup:
        bak_dir = os.path.join(os.path.dirname(db), "db_backups")
        os.makedirs(bak_dir, exist_ok=True)
        bak = os.path.join(bak_dir, f"{os.path.basename(db)}.pre_split_{time.strftime('%Y%m%d_%H%M%S')}")
        dst = sqlite3.connect(bak)
        c.backup(dst)
        ok = dst.execute("PRAGMA integrity_check").fetchone()[0]
        bn = dst.execute("SELECT COUNT(*) FROM job_listings").fetchone()[0]
        dst.close()
        if ok != "ok":
            sys.exit(f"ERR-JOBS-014 backup failed integrity check ({ok}); nothing changed. Bad backup: {bak}")
        print(f"backup: {bak} ({bn} listings, integrity ok)")

    c.execute("PRAGMA foreign_keys=ON")  # must be set outside a transaction
    fk_before = len(c.execute("PRAGMA foreign_key_check").fetchall())  # pre-existing violations are not ours to block on
    try:
        c.execute("BEGIN IMMEDIATE")      # takes the write lock; fails fast if the app is writing
    except sqlite3.OperationalError as e:
        sys.exit(f"ERR-JOBS-017 database is locked ({e}). Nothing changed.")
    try:
        c.execute(DDL)
        c.execute("INSERT OR REPLACE INTO job_descriptions(job_id, description) "
                  f"SELECT id, description FROM job_listings WHERE {HAS_DESC}")
        n2, t2 = stats(c, "SELECT COUNT(*), SUM(LENGTH(description)) FROM job_descriptions")
        # Same filtered set on both sides: every listing with a description has an identical row,
        # and no description row exists for a listing without one.
        bad = c.execute("SELECT COUNT(*) FROM job_listings j LEFT JOIN job_descriptions d ON d.job_id = j.id "
                        "WHERE (j.description IS NOT NULL AND j.description <> '' AND d.description IS NOT j.description) "
                        "OR ((j.description IS NULL OR j.description = '') AND d.job_id IS NOT NULL)").fetchone()[0]
        if (n2, t2) != (src_n, src_total) or bad:
            raise RuntimeError(f"ERR-JOBS-015 verify failed: rows {n2}/{src_n} chars {t2}/{src_total} mismatches {bad}")
        c.execute("ALTER TABLE job_listings DROP COLUMN description")
        after = stats(c, "SELECT COUNT(*), SUM(LENGTH(description)) FROM job_descriptions")
        fk_after = len(c.execute("PRAGMA foreign_key_check").fetchall())
        ic = c.execute("PRAGMA integrity_check").fetchone()[0]
        if after != (src_n, src_total) or fk_after > fk_before or ic != "ok":
            raise RuntimeError(f"ERR-JOBS-016 post-check failed: counts {after}, fk violations {fk_before}->{fk_after}, integrity {ic}")
        c.execute("COMMIT")
    except BaseException as e:
        try:
            c.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        sys.exit(f"{e}\nROLLED BACK; database unchanged.")
    try:
        c.execute("VACUUM")
    except sqlite3.Error as e:
        print(f"WARNING: VACUUM failed ({e}); migration is committed and verified, only the file size is not reclaimed.")
    print(f"migrated {n2} descriptions ({t2} chars). new size {os.path.getsize(db)/1e6:.1f} MB; "
          f"integrity: {c.execute('PRAGMA integrity_check').fetchone()[0]}; fk violations {fk_before}->{fk_after}")


if __name__ == "__main__":
    main()
