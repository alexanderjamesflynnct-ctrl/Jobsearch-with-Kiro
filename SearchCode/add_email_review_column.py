"""
Migration: add review_status to email_messages so ingested Gmail can be triaged.

review_status values:
  'pending'    – not yet reviewed (default for every ingested email)
  'irrelevant' – dismissed by the operator; not a job-search email
  'resolved'   – reviewed and acted on (e.g. applied to kanban, or intentionally kept)

Idempotent (guarded by PRAGMA table_info). Matches the add_*_column.py pattern.

Run:
    cd d:\\Source\\GoogleAIStudio\\UTX2\\JS\\SearchCode
    python add_email_review_column.py
"""
import sqlite3
from pathlib import Path


def main() -> None:
    conn = sqlite3.connect(Path(__file__).parent / "jobs.db")
    try:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(email_messages)")]
        if "review_status" not in cols:
            conn.execute(
                "ALTER TABLE email_messages ADD COLUMN review_status TEXT "
                "NOT NULL DEFAULT 'pending'"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_email_review_status "
                "ON email_messages(review_status)"
            )
            conn.commit()
            print("Added review_status column (default 'pending') + index.")
        else:
            print("review_status column already exists.")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
