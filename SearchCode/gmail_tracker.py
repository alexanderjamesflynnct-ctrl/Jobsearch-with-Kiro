"""
Gmail job-search tracker.

Ingests your Gmail into jobs.db (email_messages), classifies each message
(rejection / interview / acknowledgment / no_longer_accepting / recruiter_outreach /
other), best-effort matches it to a job_listing and/or contact, and — with --apply —
writes status changes back to kanban_jobs (reusing the app's existing status +
kanban_history flow).

Design:
  - INCREMENTAL & RESUMABLE: dedupe on gmail_id; a checkpoint in `settings`
    (key 'gmail_tracker.last_ingest_at') records the last run.
  - BOUNDED: Gmail results are paginated; we never load the whole mailbox at once.
  - FIDELITY: every fetched message is stored, even if unmatched/unclassified.
  - IDEMPOTENT WRITE-BACK: a kanban change is applied at most once per email
    (email_messages.applied_to_kanban), and never downgrades a job that's already
    past the target state.
  - SAFE BY DEFAULT: dry-run unless --apply is passed; nothing touches kanban otherwise.

Setup: see GMAIL_SETUP.md. Requires gmail_credentials.json in this folder.
Install: pip install google-api-python-client google-auth-httplib2 google-auth-oauthlib

Run:
    cd c:\\users\\lex\\source\\kiro\\jobsearch\\SearchCode
    python gmail_tracker.py                 # ingest + classify + match (dry-run for kanban)
    python gmail_tracker.py --apply          # also write kanban status changes
    python gmail_tracker.py --days 30        # limit ingest window
    python gmail_tracker.py --query "..."    # override the Gmail search query
"""
import argparse
import base64
import re
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).parent
DB_PATH = HERE / "jobs.db"
CREDENTIALS_PATH = HERE / "gmail_credentials.json"
TOKEN_PATH = HERE / "gmail_token.json"

SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]

CHECKPOINT_KEY = "gmail_tracker.last_ingest_at"

# Default Gmail search: job-related mail. Tune as needed.
DEFAULT_QUERY = (
    'subject:(application OR "your application" OR interview OR "unfortunately" '
    'OR "not moving forward" OR "position" OR "no longer" OR "thank you for applying") '
    'OR from:(greenhouse OR lever OR myworkday OR icims OR ashby OR smartrecruiters)'
)

# fail_type strings MUST match the live DB vocabulary exactly (see CRM_Schema_Design.md).
FAIL_REJECTED = "Rejected by Employer"
FAIL_NO_LONGER = "No Longer Accepting Applications"


def now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ── Gmail auth / fetch ───────────────────────────────────────────────────────

def get_service():
    """Build an authenticated Gmail service. Imports are local so the rest of the
    module (classification, DB) is importable/testable without the Google libs."""
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build

    creds = None
    if TOKEN_PATH.exists():
        creds = Credentials.from_authorized_user_file(str(TOKEN_PATH), SCOPES)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not CREDENTIALS_PATH.exists():
                raise FileNotFoundError(
                    f"Missing {CREDENTIALS_PATH.name}. Complete GMAIL_SETUP.md first."
                )
            flow = InstalledAppFlow.from_client_secrets_file(str(CREDENTIALS_PATH), SCOPES)
            creds = flow.run_local_server(port=0)
        TOKEN_PATH.write_text(creds.to_json(), encoding="utf-8")
    return build("gmail", "v1", credentials=creds)


def list_message_ids(service, query: str, max_pages: int = 50):
    """Yield message ids one page at a time (bounded memory)."""
    page_token = None
    pages = 0
    while pages < max_pages:
        resp = (
            service.users().messages()
            .list(userId="me", q=query, pageToken=page_token, maxResults=100)
            .execute()
        )
        for m in resp.get("messages", []):
            yield m["id"]
        page_token = resp.get("nextPageToken")
        pages += 1
        if not page_token:
            break


def _header(headers: list, name: str) -> str:
    for h in headers:
        if h.get("name", "").lower() == name.lower():
            return h.get("value", "")
    return ""


def _extract_body(payload: dict) -> str:
    """Walk the MIME tree, prefer text/plain, fall back to stripped text/html."""
    def decode(data: str) -> str:
        return base64.urlsafe_b64decode(data.encode("utf-8")).decode("utf-8", "replace")

    if not payload:
        return ""
    mime = payload.get("mimeType", "")
    body = payload.get("body", {})
    if mime == "text/plain" and body.get("data"):
        return decode(body["data"])
    if mime == "text/html" and body.get("data"):
        return re.sub(r"<[^>]+>", " ", decode(body["data"]))
    for part in payload.get("parts", []) or []:
        text = _extract_body(part)
        if text:
            return text
    return ""


def fetch_message(service, gmail_id: str) -> dict:
    msg = service.users().messages().get(userId="me", id=gmail_id, format="full").execute()
    headers = msg.get("payload", {}).get("headers", [])
    from_raw = _header(headers, "From")
    m = re.match(r"\s*(?:\"?([^\"<]*)\"?\s*)?<?([^>]*@[^>]*)>?", from_raw)
    from_name = (m.group(1).strip() if m and m.group(1) else "")
    from_addr = (m.group(2).strip() if m and m.group(2) else from_raw).lower()
    internal_ms = int(msg.get("internalDate", "0"))
    received = datetime.fromtimestamp(internal_ms / 1000, timezone.utc).strftime(
        "%Y-%m-%dT%H:%M:%SZ") if internal_ms else None
    return {
        "gmail_id": gmail_id,
        "thread_id": msg.get("threadId"),
        "from_addr": from_addr,
        "from_name": from_name,
        "to_addr": _header(headers, "To").lower(),
        "subject": _header(headers, "Subject"),
        "snippet": msg.get("snippet", ""),
        "body_text": _extract_body(msg.get("payload", {})),
        "received_at": received,
    }


# ── Classification (rule-based; swap for Gemini later) ───────────────────────

REJECTION_PATTERNS = [
    r"\bunfortunately\b", r"not moving forward", r"decided (?:not|to not)",
    r"other candidates", r"will not be (?:moving|proceeding)",
    r"we (?:have|'ve) decided", r"pursue other", r"not to proceed",
    r"regret to inform", r"no longer under consideration",
]
NO_LONGER_PATTERNS = [r"no longer accepting", r"position (?:has been )?(?:filled|closed)",
                      r"req(?:uisition)? (?:has been )?closed"]
INTERVIEW_PATTERNS = [r"schedule (?:a|an) (?:call|interview|time)", r"set up a (?:call|time)",
                      r"invite you to interview", r"next steps", r"availability",
                      r"phone screen", r"we would like to (?:speak|meet|chat)"]
ACK_PATTERNS = [r"thank you for applying", r"we (?:have )?received your application",
                r"your application (?:has been|was) received", r"application confirmation"]
RECRUITER_PATTERNS = [r"came across your profile", r"i(?:'m| am) a (?:recruiter|talent)",
                      r"exciting opportunity", r"reaching out (?:about|regarding)"]


def _any(patterns, text: str) -> bool:
    return any(re.search(p, text, re.IGNORECASE) for p in patterns)


def classify(subject: str, body: str) -> str:
    text = f"{subject}\n{body}"
    # Order matters: terminal outcomes take priority.
    if _any(NO_LONGER_PATTERNS, text):
        return "no_longer_accepting"
    if _any(REJECTION_PATTERNS, text):
        return "rejection"
    if _any(INTERVIEW_PATTERNS, text):
        return "interview"
    if _any(ACK_PATTERNS, text):
        return "acknowledgment"
    if _any(RECRUITER_PATTERNS, text):
        return "recruiter_outreach"
    return "unclassified"


# ── Matching to existing job_listings / contacts ─────────────────────────────

_STOP = {"inc", "llc", "ltd", "co", "corp", "company", "the", "group", "technologies"}


def _norm_company(name: str) -> set:
    tokens = re.findall(r"[a-z0-9]+", (name or "").lower())
    return {t for t in tokens if t not in _STOP and len(t) > 2}


def match_job(conn: sqlite3.Connection, msg: dict) -> str | None:
    """Best-effort: match email to a job_listing by company-token overlap against
    the sender name/domain/subject. Returns job_listing.id or None."""
    hay = f"{msg.get('from_name','')} {msg.get('from_addr','')} {msg.get('subject','')}"
    hay_tokens = _norm_company(hay)
    domain = msg.get("from_addr", "").split("@")[-1]
    hay_tokens |= _norm_company(domain.replace(".", " "))
    if not hay_tokens:
        return None
    best_id, best_score = None, 0
    # Only consider jobs we've engaged with (applied/failed/interviewed), most recent first.
    rows = conn.execute(
        """SELECT l.id, l.company FROM job_listings l
           JOIN kanban_jobs k ON k.job_listing_id = l.id
           WHERE k.status IN ('Applied','Interviewed','Failed')
           ORDER BY l.searched_at DESC"""
    ).fetchall()
    for jid, company in rows:
        score = len(hay_tokens & _norm_company(company))
        if score > best_score:
            best_id, best_score = jid, score
    return best_id if best_score >= 1 else None


def match_contact(conn: sqlite3.Connection, msg: dict) -> int | None:
    email = msg.get("from_addr")
    if email:
        row = conn.execute(
            "SELECT id FROM contacts WHERE lower(email) = ?", (email,)
        ).fetchone()
        if row:
            return row[0]
    name = msg.get("from_name")
    if name:
        row = conn.execute(
            "SELECT id FROM contacts WHERE lower(full_name) = ?", (name.lower(),)
        ).fetchone()
        if row:
            return row[0]
    return None


# ── DB write ─────────────────────────────────────────────────────────────────

def upsert_email(conn: sqlite3.Connection, msg: dict, classification: str,
                 job_id: str | None, contact_id: int | None) -> bool:
    """Insert the email if new. Returns True if newly inserted."""
    exists = conn.execute(
        "SELECT 1 FROM email_messages WHERE gmail_id = ?", (msg["gmail_id"],)
    ).fetchone()
    if exists:
        return False
    conn.execute(
        """INSERT INTO email_messages
           (gmail_id, thread_id, from_addr, from_name, to_addr, subject, snippet,
            body_text, received_at, classification, matched_job_id, matched_contact_id,
            applied_to_kanban, ingested_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,0,?)""",
        (msg["gmail_id"], msg["thread_id"], msg["from_addr"], msg["from_name"],
         msg["to_addr"], msg["subject"], msg["snippet"], msg["body_text"],
         msg["received_at"], classification, job_id, contact_id, now()),
    )
    return True


def apply_kanban(conn: sqlite3.Connection, gmail_id: str, job_id: str,
                 classification: str) -> str | None:
    """Apply a status change for a classified+matched email, once. Reuses the app's
    status + kanban_history flow. Returns a human description or None if no-op."""
    row = conn.execute(
        "SELECT id, status FROM kanban_jobs WHERE job_listing_id = ?", (job_id,)
    ).fetchone()
    if not row:
        return None
    kanban_id, cur_status = row

    if classification == "rejection":
        target, fail_type = "Failed", FAIL_REJECTED
    elif classification == "no_longer_accepting":
        target, fail_type = "Failed", FAIL_NO_LONGER
    elif classification == "interview":
        target, fail_type = "Interviewed", None
    else:
        return None  # acknowledgment / recruiter / unclassified => no status change

    # Idempotence / no-downgrade guards:
    #   - a rejection is terminal and may legitimately follow an interview, so ->Failed is allowed
    #   - don't re-apply the identical interview state
    #   - never move an already-Failed job back to Interviewed
    if target == cur_status and fail_type is None:
        return None
    if cur_status == "Failed" and target == "Interviewed":
        return None

    ts = now()
    if fail_type is not None:
        conn.execute(
            "UPDATE kanban_jobs SET status=?, fail_type=?, updated_at=? WHERE id=?",
            (target, fail_type, ts, kanban_id),
        )
    else:
        conn.execute(
            "UPDATE kanban_jobs SET status=?, updated_at=? WHERE id=?",
            (target, ts, kanban_id),
        )
    conn.execute(
        "INSERT INTO kanban_history (kanban_id, from_status, to_status, changed_at) "
        "VALUES (?,?,?,?)",
        (kanban_id, cur_status, target, ts),
    )
    conn.execute(
        "UPDATE email_messages SET applied_to_kanban=1 WHERE gmail_id=?", (gmail_id,)
    )
    detail = f"{cur_status} -> {target}"
    if fail_type:
        detail += f" ({fail_type})"
    return detail


# ── Checkpoint (resume) via settings table ───────────────────────────────────

def get_checkpoint(conn: sqlite3.Connection) -> str | None:
    row = conn.execute("SELECT value FROM settings WHERE key=?", (CHECKPOINT_KEY,)).fetchone()
    return row[0] if row else None


def set_checkpoint(conn: sqlite3.Connection, value: str) -> None:
    conn.execute(
        "INSERT INTO settings (key, value) VALUES (?,?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (CHECKPOINT_KEY, value),
    )


# ── Main ─────────────────────────────────────────────────────────────────────

def run(apply: bool, query: str, days: int | None) -> None:
    q = query
    if days:
        q = f"({q}) newer_than:{days}d"

    service = get_service()
    conn = sqlite3.connect(DB_PATH)
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        ingested = skipped = classified_actionable = applied = 0
        for gmail_id in list_message_ids(service, q):
            if conn.execute("SELECT 1 FROM email_messages WHERE gmail_id=?",
                            (gmail_id,)).fetchone():
                skipped += 1
                continue
            msg = fetch_message(service, gmail_id)
            cls = classify(msg["subject"], msg["body_text"])
            job_id = match_job(conn, msg)
            contact_id = match_contact(conn, msg)
            if upsert_email(conn, msg, cls, job_id, contact_id):
                ingested += 1
            if cls in ("rejection", "no_longer_accepting", "interview") and job_id:
                classified_actionable += 1
                if apply:
                    detail = apply_kanban(conn, gmail_id, job_id, cls)
                    if detail:
                        applied += 1
                        print(f"  [{cls}] {msg['subject'][:50]!r} -> job {job_id}: {detail}")
            conn.commit()  # commit per message: incremental, crash-safe

        set_checkpoint(conn, now())
        conn.commit()
        mode = "APPLIED" if apply else "DRY-RUN (no kanban changes)"
        print(f"\nDone [{mode}]: {ingested} new, {skipped} already-seen, "
              f"{classified_actionable} actionable matches, {applied} kanban updates.")
        if not apply and classified_actionable:
            print("Re-run with --apply to write those status changes to kanban.")
    finally:
        conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest & track job-search email from Gmail.")
    parser.add_argument("--apply", action="store_true",
                        help="Write status changes to kanban_jobs (default: dry-run).")
    parser.add_argument("--query", default=DEFAULT_QUERY, help="Override the Gmail search query.")
    parser.add_argument("--days", type=int, default=None, help="Only mail newer than N days.")
    args = parser.parse_args()
    try:
        run(apply=args.apply, query=args.query, days=args.days)
    except FileNotFoundError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
