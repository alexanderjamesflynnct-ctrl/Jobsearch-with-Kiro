import { useState, useEffect, useCallback } from "react";

const CONTACTS_API = "http://localhost:5300/api/Contacts";
const OUTREACH_API = "http://localhost:5300/api/Outreach";

const CHANNEL_LABELS = {
  linkedin_connect: "LinkedIn connect",
  linkedin_inmail: "LinkedIn InMail",
  linkedin_message: "LinkedIn message",
  email: "Email",
  phone: "Phone",
  other: "Other",
};

function fmtDate(iso) {
  if (!iso) return "";
  return iso.replace("T", " ").replace("Z", "");
}

/**
 * Full contact detail card (modal): the person's info plus every outreach touch
 * with them (channel, status, dates, and the message body). Has a "log touch"
 * affordance via the onLogTouch callback supplied by the parent.
 *
 * Props:
 *   contactId    – which contact to show
 *   jobContext   – { title, url, status } for the job row it was opened from (optional)
 *   onLogTouch() – parent opens the LogOutreachDialog (parent owns that dialog)
 *   onClose()
 *   refreshKey   – bump to force a reload of touches after a new one is logged
 */
export default function ContactCard({
  contactId,
  jobContext,
  onLogTouch,
  onClose,
  refreshKey,
}) {
  const [contact, setContact] = useState(null);
  const [touches, setTouches] = useState([]);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [cRes, oRes] = await Promise.all([
        fetch(`${CONTACTS_API}/${contactId}`),
        fetch(`${OUTREACH_API}?contact_id=${contactId}`),
      ]);
      setContact(cRes.ok ? await cRes.json() : null);
      const list = oRes.ok ? await oRes.json() : [];
      // The list omits message bodies; fetch each touch's detail (one contact has only a few).
      const details = await Promise.all(
        list.map((t) =>
          fetch(`${OUTREACH_API}/${t.id}`)
            .then((r) => (r.ok ? r.json() : null))
            .catch(() => null),
        ),
      );
      setTouches(list.map((t, i) => ({ ...t, body: details[i]?.body ?? null })));
    } finally {
      setLoading(false);
    }
  }, [contactId]);

  useEffect(() => {
    load();
  }, [load, refreshKey]);

  return (
    <div className="fail-dialog-overlay" onClick={onClose}>
      <div className="contact-card" onClick={(e) => e.stopPropagation()}>
        {loading || !contact ? (
          <div className="kanban-history-empty">Loading contact...</div>
        ) : (
          <>
            <div className="contact-card-head">
              <div>
                <div className="contact-card-name">{contact.full_name}</div>
                <div className="contact-card-sub">
                  {contact.title && <span>{contact.title}</span>}
                  {contact.role && (
                    <span className="contact-card-role">{contact.role}</span>
                  )}
                </div>
              </div>
              <button className="btn-cancel-sm" onClick={onClose}>
                ✕
              </button>
            </div>

            <div className="contact-card-facts">
              {contact.company && (
                <div>
                  <span className="cc-label">Company</span> {contact.company}
                </div>
              )}
              {jobContext?.title && (
                <div>
                  <span className="cc-label">Job</span>{" "}
                  {jobContext.url ? (
                    <a href={jobContext.url} target="_blank" rel="noreferrer">
                      {jobContext.title}
                    </a>
                  ) : (
                    jobContext.title
                  )}
                  {jobContext.status ? ` [${jobContext.status}]` : ""}
                </div>
              )}
              {contact.linkedin_url && (
                <div>
                  <span className="cc-label">LinkedIn</span>{" "}
                  <a href={contact.linkedin_url} target="_blank" rel="noreferrer">
                    {contact.linkedin_url}
                  </a>
                </div>
              )}
              {contact.email && (
                <div>
                  <span className="cc-label">Email</span> {contact.email}
                </div>
              )}
              {contact.phone && (
                <div>
                  <span className="cc-label">Phone</span> {contact.phone}
                </div>
              )}
              {contact.connection_hook && (
                <div>
                  <span className="cc-label">Hook</span> {contact.connection_hook}
                </div>
              )}
              {contact.notes && (
                <div>
                  <span className="cc-label">Notes</span> {contact.notes}
                </div>
              )}
            </div>

            <div className="contact-card-touches-head">
              <span className="kanban-move-label">
                Touches ({touches.length})
              </span>
              <button className="btn-save-sm" onClick={onLogTouch}>
                + Log touch
              </button>
            </div>

            {touches.length === 0 ? (
              <div className="kanban-history-empty">
                No outreach logged yet.
              </div>
            ) : (
              <div className="contact-card-touch-list">
                {touches.map((t) => (
                  <div key={t.id} className="outreach-msg">
                    <div className="outreach-msg-meta">
                      {CHANNEL_LABELS[t.channel] || t.channel} · {t.status}
                      {t.sent_at ? ` · sent ${fmtDate(t.sent_at)}` : ""}
                      {t.response_at ? ` · replied ${fmtDate(t.response_at)}` : ""}
                    </div>
                    {t.subject && (
                      <div className="outreach-msg-subject">{t.subject}</div>
                    )}
                    {t.body ? (
                      <div className="outreach-msg-body">{t.body}</div>
                    ) : (
                      <div className="outreach-msg-empty">
                        (no message text recorded)
                      </div>
                    )}
                  </div>
                ))}
              </div>
            )}
          </>
        )}
      </div>
    </div>
  );
}
