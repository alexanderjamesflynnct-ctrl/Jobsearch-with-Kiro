#!/usr/bin/env python3
"""Create a new, EMPTY jobs.db (schema only) for fresh installs and the public repo.

Usage:  python create_empty_jobs_db.py [path]      (default: jobs.db next to this script)

Safety: refuses to touch a file that already exists. There is intentionally no
--force option, so a real database can never be overwritten by this script.
"""
import sqlite3
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def main() -> int:
    target = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "jobs.db"
    if target.exists():
        print(f"Refusing to continue: {target} already exists. Nothing was changed.")
        return 1
    schema = (HERE / "schema.sql").read_text(encoding="utf-8")
    con = sqlite3.connect(str(target))
    try:
        con.executescript(schema)
        con.commit()
    finally:
        con.close()
    print(f"Created empty database: {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
