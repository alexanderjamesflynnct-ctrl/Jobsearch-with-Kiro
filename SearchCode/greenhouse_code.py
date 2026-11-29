"""Print the newest Greenhouse application security code from Gmail (read-only).

Usage: python greenhouse_code.py [--minutes 10] [--company Gusto]
Prints only the 8-character code (or nothing + exit 1 if none found).
Uses the existing gmail.readonly token; reads nothing except Greenhouse code emails.
"""
import argparse, base64, re, sys
from pathlib import Path
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build

TOKEN = Path(__file__).parent / "gmail_token.json"
SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]

def body_text(payload):
    out = []
    def walk(p):
        d = p.get("body", {}).get("data")
        if d:
            out.append(base64.urlsafe_b64decode(d + "==").decode("utf-8", "ignore"))
        for c in p.get("parts", []) or []:
            walk(c)
    walk(payload)
    return "\n".join(out)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--minutes", type=int, default=10)
    ap.add_argument("--company", default="")
    a = ap.parse_args()
    creds = Credentials.from_authorized_user_file(str(TOKEN), SCOPES)
    svc = build("gmail", "v1", credentials=creds, cache_discovery=False)
    q = f'from:greenhouse-mail.io subject:"security code" newer_than:1d'
    if a.company:
        q += f' "{a.company}"'
    res = svc.users().messages().list(userId="me", q=q, maxResults=5).execute()
    import time
    for m in res.get("messages", []):
        msg = svc.users().messages().get(userId="me", id=m["id"], format="full").execute()
        age_min = (time.time() * 1000 - int(msg["internalDate"])) / 60000
        if age_min > a.minutes:
            continue
        txt = body_text(msg["payload"]) or msg.get("snippet", "")
        subj = next((h["value"] for h in msg["payload"]["headers"] if h["name"] == "Subject"), "")
        # Prefer a token alone on its own line, then any 8-char token containing a digit.
        alone = [l.strip() for l in txt.splitlines() if re.fullmatch(r"[A-Za-z0-9]{8}", l.strip())]
        withdigit = [t for t in re.findall(r"\b[A-Za-z0-9]{8}\b", txt) if re.search(r"\d", t)]
        cands = alone + withdigit
        m2 = re.match(r"(.*)", cands[0]) if cands else None
        if m2:
            print(m2.group(1))
            sys.stderr.write(f"[{int(age_min)} min ago] {subj}\n")
            return
    sys.exit(1)

main()
