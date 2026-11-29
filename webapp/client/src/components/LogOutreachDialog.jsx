import { useState } from "react";

const CHANNELS = [
  { value: "linkedin_connect", label: "LinkedIn connect" },
  { value: "linkedin_inmail", label: "LinkedIn InMail" },
  { value: "linkedin_message", label: "LinkedIn message" },
  { value: "email", label: "Email" },
  { value: "phone", label: "Phone" },
  { value: "other", label: "Other" },
];

const STATUSES = ["planned", "sent", "accepted", "replied", "no_response", "bounced"];

/**
 * Modal to log an outreach touch to a contact, capturing the actual message sent.
 * Used on the Outreach tab both for a first touch and for follow-ups.
 *
 * Props:
 *   contactName  – display name for the header
 *   onSubmit(payload) – async; payload = { channel, status, subject, body }
 *   onCancel()
 */
export default function LogOutreachDialog({ contactName, onSubmit, onCancel }) {
  const [channel, setChannel] = useState("linkedin_message");
  const [status, setStatus] = useState("sent");
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const [saving, setSaving] = useState(false);

  const isEmail = channel === "email";

  const submit = async () => {
    setSaving(true);
    try {
      await onSubmit({
        channel,
        status,
        subject: isEmail ? subject : "",
        body,
      });
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="fail-dialog-overlay" onClick={onCancel}>
      <div
        className="fail-dialog log-outreach-dialog"
        onClick={(e) => e.stopPropagation()}
      >
        <h3>Log outreach{contactName ? ` — ${contactName}` : ""}</h3>

        <div className="log-field">
          <label>Channel</label>
          <select
            className="kanban-move-select"
            value={channel}
            onChange={(e) => setChannel(e.target.value)}
          >
            {CHANNELS.map((c) => (
              <option key={c.value} value={c.value}>
                {c.label}
              </option>
            ))}
          </select>
        </div>

        <div className="log-field">
          <label>Status</label>
          <select
            className="kanban-move-select"
            value={status}
            onChange={(e) => setStatus(e.target.value)}
          >
            {STATUSES.map((s) => (
              <option key={s} value={s}>
                {s}
              </option>
            ))}
          </select>
        </div>

        {isEmail && (
          <div className="log-field">
            <label>Subject</label>
            <input
              className="kanban-note-input"
              type="text"
              value={subject}
              onChange={(e) => setSubject(e.target.value)}
              placeholder="Email subject"
            />
          </div>
        )}

        <div className="log-field">
          <label>Message sent</label>
          <textarea
            className="kanban-note-input"
            rows={6}
            value={body}
            onChange={(e) => setBody(e.target.value)}
            placeholder="Paste the exact message you sent..."
          />
        </div>

        <div className="fail-dialog-actions">
          <button className="btn-run" onClick={submit} disabled={saving}>
            {saving ? "Saving..." : "Save"}
          </button>
          <button className="btn-cancel-sm" onClick={onCancel}>
            Cancel
          </button>
        </div>
      </div>
    </div>
  );
}
