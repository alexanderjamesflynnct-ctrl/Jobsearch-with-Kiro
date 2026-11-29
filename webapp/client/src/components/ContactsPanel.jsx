import { useState, useEffect, useCallback } from "react";

// CRM endpoints (same host/convention as the rest of the client, e.g. Kanban.jsx).
const CONTACTS_API = "http://localhost:5300/api/Contacts";
const OUTREACH_API = "http://localhost:5300/api/Outreach";

const ROLES = ["recruiter", "hiring_manager", "team_member", "referral", "other"];
const CHANNELS = ["linkedin_connect", "linkedin_inmail", "email", "phone", "other"];
const OUTREACH_STATUSES = [
  "planned",
  "sent",
  "accepted",
  "replied",
  "no_response",
  "bounced",
];

/**
 * Contacts + outreach panel for a single job listing. Shown inside the expanded
 * kanban card. Lists the people attached to this job's company, each with their
 * outreach touches, and lets you add a contact / log + advance outreach.
 */
export default function ContactsPanel({ jobListingId, company }) {
  const [contacts, setContacts] = useState([]);
  const [outreachByContact, setOutreachByContact] = useState({});
  const [loading, setLoading] = useState(true);
  const [adding, setAdding] = useState(false);
  const [form, setForm] = useState({
    full_name: "",
    title: "",
    role: "recruiter",
    linkedin_url: "",
    connection_hook: "",
  });

  const loadOutreach = useCallback(async (contactId) => {
    const res = await fetch(`${OUTREACH_API}?contact_id=${contactId}`);
    const rows = await res.json();
    setOutreachByContact((prev) => ({ ...prev, [contactId]: rows }));
  }, []);

  const loadContacts = useCallback(async () => {
    setLoading(true);
    try {
      const res = await fetch(
        `${CONTACTS_API}?job_listing_id=${encodeURIComponent(jobListingId)}`,
      );
      const rows = await res.json();
      setContacts(rows);
      await Promise.all(rows.map((c) => loadOutreach(c.id)));
    } finally {
      setLoading(false);
    }
  }, [jobListingId, loadOutreach]);

  useEffect(() => {
    loadContacts();
  }, [loadContacts]);

  const addContact = async () => {
    if (!form.full_name.trim()) return;
    setAdding(true);
    try {
      await fetch(CONTACTS_API, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ...form,
          full_name: form.full_name.trim(),
          company: company || "",
          job_listing_id: jobListingId,
          source: "manual",
        }),
      });
      setForm({
        full_name: "",
        title: "",
        role: "recruiter",
        linkedin_url: "",
        connection_hook: "",
      });
      await loadContacts();
    } finally {
      setAdding(false);
    }
  };

  const addOutreach = async (contactId, channel) => {
    await fetch(OUTREACH_API, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        contact_id: String(contactId),
        job_listing_id: jobListingId,
        channel,
        status: "planned",
      }),
    });
    loadOutreach(contactId);
  };

  const setOutreachStatus = async (contactId, outreachId, status) => {
    await fetch(`${OUTREACH_API}/${outreachId}/status`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ status }),
    });
    loadOutreach(contactId);
  };

  if (loading) {
    return <div className="kanban-history-empty">Loading contacts...</div>;
  }

  return (
    <div className="crm-panel">
      <div className="kanban-notes-header">
        <span className="kanban-move-label">Contacts</span>
        <span className="kanban-notes-count">{contacts.length}</span>
      </div>

      {contacts.length > 0 && (
        <div className="crm-contact-list">
          {contacts.map((c) => (
            <div key={c.id} className="crm-contact">
              <div className="crm-contact-head">
                <span className="crm-contact-name">{c.full_name}</span>
                {c.role && <span className="crm-contact-role">{c.role}</span>}
              </div>
              {c.title && <div className="crm-contact-title">{c.title}</div>}
              {c.connection_hook && (
                <div className="crm-contact-hook">🔗 {c.connection_hook}</div>
              )}
              {c.linkedin_url && (
                <a
                  href={c.linkedin_url}
                  target="_blank"
                  rel="noreferrer"
                  className="kanban-tile-link"
                >
                  LinkedIn →
                </a>
              )}

              <div className="crm-outreach-list">
                {(outreachByContact[c.id] || []).map((o) => (
                  <div key={o.id} className="crm-outreach">
                    <span className="crm-outreach-channel">{o.channel}</span>
                    <select
                      className="kanban-move-select crm-outreach-status"
                      value={o.status}
                      onChange={(e) =>
                        setOutreachStatus(c.id, o.id, e.target.value)
                      }
                    >
                      {OUTREACH_STATUSES.map((s) => (
                        <option key={s} value={s}>
                          {s}
                        </option>
                      ))}
                    </select>
                    {o.sent_at && (
                      <span className="crm-outreach-when">
                        sent {o.sent_at.slice(0, 10)}
                      </span>
                    )}
                  </div>
                ))}

                <div className="crm-add-outreach">
                  {CHANNELS.map((ch) => (
                    <button
                      key={ch}
                      className="btn-save-sm crm-channel-btn"
                      onClick={() => addOutreach(c.id, ch)}
                      title={`Log a ${ch} touch`}
                    >
                      + {ch.replace("linkedin_", "li ")}
                    </button>
                  ))}
                </div>
              </div>
            </div>
          ))}
        </div>
      )}

      <div className="crm-add-contact">
        <input
          className="kanban-note-input"
          type="text"
          placeholder="Full name"
          value={form.full_name}
          onChange={(e) => setForm({ ...form, full_name: e.target.value })}
        />
        <input
          className="kanban-note-input"
          type="text"
          placeholder="Title (e.g. HR Recruiter)"
          value={form.title}
          onChange={(e) => setForm({ ...form, title: e.target.value })}
        />
        <div className="crm-form-row">
          <select
            className="kanban-move-select"
            value={form.role}
            onChange={(e) => setForm({ ...form, role: e.target.value })}
          >
            {ROLES.map((r) => (
              <option key={r} value={r}>
                {r}
              </option>
            ))}
          </select>
        </div>
        <input
          className="kanban-note-input"
          type="text"
          placeholder="LinkedIn URL"
          value={form.linkedin_url}
          onChange={(e) => setForm({ ...form, linkedin_url: e.target.value })}
        />
        <input
          className="kanban-note-input"
          type="text"
          placeholder="Connection hook (e.g. Fellow Rowan grad)"
          value={form.connection_hook}
          onChange={(e) =>
            setForm({ ...form, connection_hook: e.target.value })
          }
        />
        <button
          className="btn-save-sm"
          onClick={addContact}
          disabled={adding || !form.full_name.trim()}
        >
          {adding ? "Adding..." : "Add Contact"}
        </button>
      </div>
    </div>
  );
}
