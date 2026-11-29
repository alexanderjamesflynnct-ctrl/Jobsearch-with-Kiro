#!/usr/bin/env python3
"""Safe maintenance for jobs.db. Run with the tracker app STOPPED.
  python db_maintenance.py check            integrity + timestamp-format + status/history report
  python db_maintenance.py backup           consistent timestamped copy (VACUUM INTO) in ./db_backups, keeps last 14
  python db_maintenance.py fix              backup, REINDEX, normalize timestamps to ISO 'YYYY-MM-DDTHH:MM:SSZ', VACUUM
"""
import sqlite3, sys, os, re, shutil, datetime
HERE = os.path.dirname(os.path.abspath(__file__)); DB = os.path.join(HERE, "jobs.db"); BK = os.path.join(HERE, "db_backups")
COLS = [("kanban_jobs", "updated_at"), ("kanban_history", "changed_at"), ("kanban_notes", "created_at")]
def conn(): return sqlite3.connect(DB, timeout=30)
def backup():
    os.makedirs(BK, exist_ok=True); out = os.path.join(BK, "jobs_" + datetime.datetime.now().strftime("%Y%m%d_%H%M%S") + ".db")
    try:
        c = conn(); c.execute(f"vacuum into '{out}'"); c.close()
    except sqlite3.OperationalError as e:  # e.g. network/mounted drive without file locking: plain copy (app must be stopped)
        print("vacuum into failed (", e, ") - using file copy"); shutil.copy2(DB, out)
    import tempfile; tmp = os.path.join(tempfile.mkdtemp(), "chk.db"); shutil.copy2(out, tmp)  # check a temp copy so no journal files land next to the backup
    chk = sqlite3.connect(tmp).execute("pragma integrity_check").fetchone()[0]
    print("backup", out, "integrity:", chk)
    old = sorted(f for f in os.listdir(BK) if f.startswith("jobs_"))[:-14]
    for f in old: os.remove(os.path.join(BK, f))
def badfmt(c):
    return {f"{t}.{col}": c.execute(f"select count(*) from {t} where {col} glob '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9] *'").fetchone()[0] for t, col in COLS}
def check():
    c = conn(); r = c.execute("pragma integrity_check").fetchall(); print("integrity:", r[:3] if r != [("ok",)] else "ok")
    print("space-format timestamps (should be 0):", badfmt(c))
    mm = c.execute("select count(*) from kanban_jobs k join kanban_history h on h.id=(select max(id) from kanban_history where kanban_id=k.id) where k.status<>h.to_status").fetchone()[0]
    print("jobs whose status differs from last history row:", mm, "(a few old April/May rows are expected)")
def fix():
    backup(); c = conn(); c.execute("reindex")
    for t, col in COLS:
        c.execute(f"update {t} set {col}=substr({col},1,10)||'T'||substr({col},12,8)||'Z' where {col} glob '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9] [0-9][0-9]:[0-9][0-9]:[0-9][0-9]'")
    c.commit(); c.execute("vacuum"); c.close(); check()
if __name__ == "__main__":
    {"check": check, "backup": backup, "fix": fix}.get(sys.argv[1] if len(sys.argv) > 1 else "check", check)()
