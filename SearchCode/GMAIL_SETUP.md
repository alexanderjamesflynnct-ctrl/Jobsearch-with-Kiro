# Gmail Tracking — One-Time Setup Guide

This sets up read access to your own Gmail so the job-search app can ingest
application/rejection/interview emails into `jobs.db` (`email_messages` table) and
auto-update kanban status.

**You do this once, in your own Google account.** No code touches Gmail until you finish
this and place the credential file. The app never sees your Google password — OAuth issues
a token scoped only to what you approve.

---

## What access we're requesting (and why)

| Scope | What it allows | Why we need it |
|-------|----------------|----------------|
| `gmail.readonly` | Read messages, search, read labels | Ingest + classify application emails. **Start here.** |
| `gmail.modify` *(optional, later)* | Above + add/remove **labels** | Only if you want the tool to auto-label mail (e.g. `JobSearch/Rejected`). Still **cannot delete** mail. |

We start with **readonly**. Nothing is sent, nothing is deleted, nothing is modified.
Add `gmail.modify` only later if you decide you want auto-labeling.

---

## Step 1 — Create / pick a Google Cloud project

1. Go to https://console.cloud.google.com/
2. Top bar → project dropdown → **New Project**.
3. Name it something like `jobsearch-gmail` → **Create**. Select it once created.

## Step 2 — Enable the Gmail API

1. Left menu → **APIs & Services → Library**.
2. Search **Gmail API** → click it → **Enable**.

## Step 3 — Configure the OAuth consent screen

1. **APIs & Services → OAuth consent screen**.
2. User type: **External** → **Create**. (External is fine for a personal Gmail; you'll
   just add yourself as a test user, so no Google review is needed.)
3. Fill required fields: App name (`Jobsearch Gmail`), your email for support + developer
   contact. Leave the rest default → **Save and Continue**.
4. **Scopes** page: you can skip adding scopes here (the app requests them at runtime) →
   **Save and Continue**.
5. **Test users** page → **Add Users** → add **your own Gmail address** → **Save and Continue**.
   > Important: while the app is in "Testing" mode, only listed test users can authorize it.
   > That's exactly what we want — just you.

## Step 4 — Create the OAuth client credentials

1. **APIs & Services → Credentials → Create Credentials → OAuth client ID**.
2. Application type: **Desktop app**.
3. Name: `jobsearch-desktop` → **Create**.
4. In the dialog → **Download JSON**.
5. Save that file as:

   ```
   c:\users\lex\source\kiro\jobsearch\SearchCode\gmail_credentials.json
   ```

   > This is the OAuth *client* file (identifies the app). It is NOT your inbox and NOT a
   > password, but still treat it as a secret — see the security note below.

## Step 5 — First run (later, once the tracker exists)

The first time the tracker runs, it will:
1. Open your browser to Google's consent screen.
2. You approve the read access for your test-user account.
3. Google hands back a **token**, saved locally as `gmail_token.json`.
4. Every run after that uses the saved token silently (it auto-refreshes).

Nothing runs against Gmail until you've completed Steps 1–4 and the tracker (task #5) is built.

---

## Security notes (important)

- **Both files stay out of source control.** Add these to `.gitignore` (the tracker task
  will also do this):
  ```
  gmail_credentials.json
  gmail_token.json
  ```
  This follows the project rule that no credentials live in a repo.
- `gmail_token.json` grants read access to your mail until revoked — treat it like a password.
- **Revoke anytime** at https://myaccount.google.com/permissions (remove "Jobsearch Gmail").
- The token is scoped to **readonly** — even if leaked, it cannot send or delete your mail.
- All ingested mail stays **local** in `jobs.db`. Nothing is transmitted anywhere.

---

## Python packages the tracker will need (install later, not now)

```
pip install google-api-python-client google-auth-httplib2 google-auth-oauthlib
```

---

## Checklist before we build the tracker (task #5)

- [ ] Gmail API enabled in a Cloud project
- [ ] OAuth consent screen configured, your email added as a **test user**
- [ ] Desktop OAuth client created, JSON downloaded to
      `SearchCode\gmail_credentials.json`
- [ ] Decided scope: **readonly** to start (recommended), `modify` only if you want auto-labeling

When those are done, tell me and I'll wire up `gmail_tracker.py`.
