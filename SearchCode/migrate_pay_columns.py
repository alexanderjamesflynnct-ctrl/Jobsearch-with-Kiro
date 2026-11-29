r"""
migrate_pay_columns.py - add numeric pay columns (salary_min, salary_max) to job_listings and fill them
in from the existing salary text, so the Apply Queue can filter by pay range.

    python migrate_pay_columns.py            # makes a verified backup first, then migrates
    python migrate_pay_columns.py --dry-run  # shows what would change, writes nothing

Safe to run more than once: it only adds missing columns and fills rows that are still empty.
"""
import argparse, hashlib, shutil, sqlite3, sys
from datetime import datetime
from pathlib import Path

import ats_discovery as ad

HERE = Path(__file__).parent


def sha(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--db", default=str(HERE / "jobs.db"))
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()

    db = Path(a.db)
    conn = sqlite3.connect(db)
    have = {r[1] for r in conn.execute("PRAGMA table_info(job_listings)")}
    todo = [c for c in ("salary_min", "salary_max") if c not in have]
    rows = conn.execute("SELECT id, salary FROM job_listings WHERE salary IS NOT NULL AND TRIM(salary) != '' "
                        + ("" if todo else "AND salary_max IS NULL")).fetchall()
    fills = [(r[0], ad.parse_salary(r[1])) for r in rows]
    fills = [(i, s) for i, s in fills if s]
    print(f"Columns to add: {todo or 'none'}   Rows with parseable pay: {len(fills)} of {len(rows)} with salary text")
    if a.dry_run:
        return 0
    conn.close()

    if todo or fills:
        backups = HERE / "backups"
        backups.mkdir(exist_ok=True)
        bak = backups / f"jobs_{datetime.now():%Y%m%d_%H%M}_pre-paycols.db"
        shutil.copy2(db, bak)
        if sha(db) != sha(bak):
            print("Backup verification FAILED; nothing changed.")
            return 1
        print("Backup verified:", bak.name)

    conn = sqlite3.connect(db)
    for c in todo:
        conn.execute(f"ALTER TABLE job_listings ADD COLUMN {c} INTEGER")
    conn.executemany("UPDATE job_listings SET salary_min = ?, salary_max = ? WHERE id = ?",
                     [(int(s[0]), int(s[1]), i) for i, s in fills])
    conn.commit()
    n = conn.execute("SELECT COUNT(*) FROM job_listings WHERE salary_max IS NOT NULL").fetchone()[0]
    print(f"Done. {n} listings now have numeric pay.")
    conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
