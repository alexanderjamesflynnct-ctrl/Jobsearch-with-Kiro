"""
Seed the CRM with the Tyndale Software Development Manager contacts and their
planned outreach. Idempotent — re-running will not create duplicates.

Contacts:
  - Ugandhar Vuyyuru  (Business Analyst; fellow Rowan University grad)
  - Sarah Pashley     (HR Recruiter; posted the job)

Outreach rows are created at status 'planned' (nothing sent yet). Flip to 'sent'
with a sent_at timestamp when you actually send them.

Run:
    cd c:\\users\\lex\\source\\kiro\\jobsearch\\SearchCode
    python seed_tyndale_crm.py
"""
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

JOB_ID = "li_4454535360"
COMPANY = "Tyndale Company, Inc."


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


CONTACTS = [
    {
        "full_name": "Ugandhar Vuyyuru",
        "first_name": "Ugandhar",
        "last_name": "Vuyyuru",
        "title": "Business Analyst",
        "role": "team_member",
        "source": "linkedin_job",
        "connection_hook": "Fellow Rowan University grad (confirmed)",
        "notes": "Listed contact on the Tyndale SDM req. Peer angle; not the decision-maker "
                 "but talks to hiring managers. Lead with shared alma mater.",
    },
    {
        "full_name": "Sarah Pashley",
        "first_name": "Sarah",
        "last_name": "Pashley",
        "title": "HR Recruiter",
        "role": "recruiter",
        "source": "linkedin_job",
        "connection_hook": None,
        "notes": "Posted the Tyndale SDM job. Recruiter-facing; lead with the requirements match "
                 "(C#/.NET, team leadership, secure SDLC, responsible AI-assisted dev).",
    },
]

# channel, body — planned outreach per contact (keyed by full_name)
OUTREACH = {
    "Ugandhar Vuyyuru": [
        {
            "channel": "linkedin_connect",
            "subject": None,
            "body": ("Hi Ugandhar — fellow Rowan grad here. I just applied for the Software "
                     "Development Manager role at Tyndale and saw you're on the team. Would love "
                     "to connect and hear what it's like building there. Either way, always good "
                     "to know another Prof in the Philly tech scene. — Alex"),
        },
    ],
    "Sarah Pashley": [
        {
            "channel": "linkedin_connect",
            "subject": None,
            "body": ("Hi Sarah — I applied for the Software Development Manager role you posted at "
                     "Tyndale. 20+ yrs in C#/.NET, 5 leading engineering teams (secure SDLC, vuln "
                     "mgmt), and hands-on with responsible AI-assisted development. Wanted to "
                     "connect directly and flag my interest. — Alex Flynn"),
        },
    ],
}


def get_or_create_contact(conn: sqlite3.Connection, c: dict) -> int:
    row = conn.execute(
        "SELECT id FROM contacts WHERE full_name = ? AND company = ? "
        "AND IFNULL(job_listing_id,'') = ?",
        (c["full_name"], COMPANY, JOB_ID),
    ).fetchone()
    if row:
        print(f"  contact exists: {c['full_name']} (id={row[0]})")
        return row[0]
    ts = now()
    cur = conn.execute(
        """INSERT INTO contacts
           (full_name, first_name, last_name, title, company, job_listing_id, role,
            source, connection_hook, notes, created_at, updated_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
        (c["full_name"], c["first_name"], c["last_name"], c["title"], COMPANY, JOB_ID,
         c["role"], c["source"], c.get("connection_hook"), c["notes"], ts, ts),
    )
    print(f"  contact created: {c['full_name']} (id={cur.lastrowid})")
    return cur.lastrowid


def ensure_outreach(conn: sqlite3.Connection, contact_id: int, o: dict) -> None:
    row = conn.execute(
        "SELECT id FROM outreach WHERE contact_id = ? AND channel = ? "
        "AND IFNULL(job_listing_id,'') = ?",
        (contact_id, o["channel"], JOB_ID),
    ).fetchone()
    if row:
        print(f"    outreach exists: {o['channel']} (id={row[0]})")
        return
    ts = now()
    cur = conn.execute(
        """INSERT INTO outreach
           (contact_id, job_listing_id, channel, direction, status, subject, body,
            created_at, updated_at)
           VALUES (?,?,?,?,?,?,?,?,?)""",
        (contact_id, JOB_ID, o["channel"], "outbound", "planned",
         o.get("subject"), o["body"], ts, ts),
    )
    print(f"    outreach created: {o['channel']} status=planned (id={cur.lastrowid})")


def main() -> None:
    conn = sqlite3.connect(Path(__file__).parent / "jobs.db")
    try:
        job = conn.execute(
            "SELECT company FROM job_listings WHERE id = ?", (JOB_ID,)
        ).fetchone()
        if not job:
            print(f"ERROR: job_listing {JOB_ID} not found — aborting.")
            return
        for c in CONTACTS:
            cid = get_or_create_contact(conn, c)
            for o in OUTREACH.get(c["full_name"], []):
                ensure_outreach(conn, cid, o)
        conn.commit()
        print("Done.")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
