import { useState, useEffect, useCallback } from "react";
import { anonymize as anonFn } from "../utils/anonymize";
import LogOutreachDialog from "../components/LogOutreachDialog";
import ContactCard from "../components/ContactCard";

const OUTREACH_API = "http://localhost:5300/api/Outreach";

const OUTREACH_STATUSES = [
  "planned",
  "sent",
  "accepted",
  "replied",
  "no_response",
  "bounced",
];

const CHANNEL_LABELS = {
  linkedin_connect: "LinkedIn connect",
  linkedin_inmail: "LinkedIn InMail",
  email: "Email",
  phone: "Phone",
  other: "Other",
};

const STATUS_CLASS = {
  planned: "o-status-planned",
  sent: "o-status-sent",
  accepted: "o-status-accepted",
  replied: "o-status-replied",
  no_response: "o-status-noresp",
  bounced: "o-status-bounced",
};

// Sort keys → the row field each sorts on.
const SORT_FIELDS = {
  contact: "contact_name",
  company: "company",
  job: "job_title",
};

function fmtDate(iso) {
  if (!iso) return "—";
  return iso.replace("T", " ").replace("Z", "");
}

/**
 * Outreach tab: one flat, filterable, sortable list of every contact/touch —
 * who was contacted, at what company, for which job, how, and when. A 3-way
 * filter switches between all contacts, only-contacted (the activity log), and
 * not-contacted (the worklist). Status is editable inline.
 */
export default function Outreach({ anonymize }) {
  const [rows, setRows] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [contactFilter, setContactFilter] = useState("all"); // all | contacted | not_contacted
  const [sortBy, setSortBy] = useState("contact"); // contact | company | job
  const [sortDir, setSortDir] = useState("asc"); // asc | desc
  const [dialogRow, setDialogRow] = useState(null); // row we're logging outreach for
  const [cardRow, setCardRow] = useState(null); // row whose contact card is open
  const [cardRefresh, setCardRefresh] = useState(0); // bump to reload the open card

  const co = (name) => (anonymize ? anonFn(name) : name);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await fetch(`${OUTREACH_API}/log`);
      setRows(await res.json());
    } catch {
      setError("Could not reach API.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const setStatus = async (outreachId, status) => {
    await fetch(`${OUTREACH_API}/${outreachId}/status`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ status }),
    });
    load();
  };

  // Save an outreach touch (with message content) from the dialog — works for
  // both a first touch and a follow-up to an already-contacted person.
  const submitOutreach = async ({ channel, status, subject, body }) => {
    await fetch(OUTREACH_API, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        contact_id: String(dialogRow.contact_id),
        job_listing_id: dialogRow.contact_job_id || dialogRow.job_listing_id || null,
        channel,
        status,
        subject,
        body,
      }),
    });
    setDialogRow(null);
    setCardRefresh((n) => n + 1); // reload the contact card if it's open
    load();
  };

  const toggleSort = (key) => {
    if (sortBy === key) {
      setSortDir((d) => (d === "asc" ? "desc" : "asc"));
    } else {
      setSortBy(key);
      setSortDir("asc");
    }
  };

  const sortArrow = (key) => (sortBy === key ? (sortDir === "asc" ? " ▲" : " ▼") : "");

  const contactedCount = rows.filter((r) => r.outreach_id != null).length;
  const notContactedCount = rows.filter((r) => r.outreach_id == null).length;

  const visible = rows
    .filter((r) => {
      const contacted = r.outreach_id != null;
      if (contactFilter === "contacted" && !contacted) return false;
      if (contactFilter === "not_contacted" && contacted) return false;
      if (statusFilter && r.status !== statusFilter) return false;
      if (search) {
        const hay = `${r.contact_name} ${r.company} ${r.job_title}`.toLowerCase();
        if (!hay.includes(search.toLowerCase())) return false;
      }
      return true;
    })
    .sort((a, b) => {
      const field = SORT_FIELDS[sortBy];
      const av = (a[field] || "").toString().toLowerCase();
      const bv = (b[field] || "").toString().toLowerCase();
      const cmp = av.localeCompare(bv);
      return sortDir === "asc" ? cmp : -cmp;
    });

  const statusFilterDisabled = contactFilter === "not_contacted";

  if (loading) return <div className="loading">Loading outreach...</div>;

  return (
    <div className="outreach-page">
      <div className="outreach-header">
        <h2>Outreach</h2>
        <input
          className="kanban-search"
          type="text"
          placeholder="Filter by person, company, or job..."
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />

        <div className="outreach-seg" role="group" aria-label="Contact filter">
          <button
            className={contactFilter === "all" ? "seg-btn seg-active" : "seg-btn"}
            onClick={() => setContactFilter("all")}
          >
            All ({rows.length})
          </button>
          <button
            className={contactFilter === "contacted" ? "seg-btn seg-active" : "seg-btn"}
            onClick={() => setContactFilter("contacted")}
          >
            Contacted ({contactedCount})
          </button>
          <button
            className={
              contactFilter === "not_contacted" ? "seg-btn seg-active" : "seg-btn"
            }
            onClick={() => setContactFilter("not_contacted")}
          >
            Not contacted ({notContactedCount})
          </button>
        </div>

        <select
          className="kanban-move-select outreach-status-filter"
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          disabled={statusFilterDisabled}
          title={
            statusFilterDisabled
              ? "Status filter doesn't apply to not-contacted rows"
              : "Filter by outreach status"
          }
        >
          <option value="">All statuses</option>
          {OUTREACH_STATUSES.map((s) => (
            <option key={s} value={s}>
              {s}
            </option>
          ))}
        </select>
        <span className="kanban-total">{visible.length} shown</span>
      </div>

      {error && <div className="msg error">{error}</div>}

      <div className="outreach-table-wrap">
        <table className="outreach-table">
          <thead>
            <tr>
              <th className="o-card-col"></th>
              <th className="o-sortable" onClick={() => toggleSort("contact")}>
                Contact{sortArrow("contact")}
              </th>
              <th className="o-sortable" onClick={() => toggleSort("company")}>
                Company{sortArrow("company")}
              </th>
              <th className="o-sortable" onClick={() => toggleSort("job")}>
                Job{sortArrow("job")}
              </th>
              <th>Channel</th>
              <th>Status</th>
              <th>Sent</th>
              <th>Response</th>
            </tr>
          </thead>
          <tbody>
            {visible.length === 0 ? (
              <tr>
                <td colSpan={8} className="outreach-empty">
                  Nothing matches the current filter.
                </td>
              </tr>
            ) : (
              visible.map((r) => {
                const contacted = r.outreach_id != null;
                const rowKey = contacted ? `o${r.outreach_id}` : `c${r.contact_id}`;
                return (
                  <tr key={rowKey} className={contacted ? "" : "outreach-row-new"}>
                    <td className="o-card-col">
                      <button
                        className="outreach-card-btn"
                        onClick={() => setCardRow(r)}
                        title="Open contact card"
                      >
                        🪪
                      </button>
                    </td>
                    <td>
                      <div className="outreach-contact">
                        {r.contact_linkedin ? (
                          <a href={r.contact_linkedin} target="_blank" rel="noreferrer">
                            {r.contact_name}
                          </a>
                        ) : (
                          r.contact_name
                        )}
                      </div>
                      {r.contact_role && (
                        <div className="outreach-role">{r.contact_role}</div>
                      )}
                    </td>
                    <td>{co(r.company) || "—"}</td>
                    <td>
                      {r.job_url ? (
                        <a href={r.job_url} target="_blank" rel="noreferrer">
                          {r.job_title || "(job)"}
                        </a>
                      ) : (
                        r.job_title || "—"
                      )}
                      {r.job_status && (
                        <span className="outreach-jobstatus"> [{r.job_status}]</span>
                      )}
                    </td>
                    {contacted ? (
                      <>
                        <td>
                          {CHANNEL_LABELS[r.channel] || r.channel}
                          {r.touch_count > 1 && (
                            <span className="outreach-touch-count">
                              · {r.touch_count} touches
                            </span>
                          )}
                        </td>
                        <td>
                          <select
                            className={`outreach-status-select ${STATUS_CLASS[r.status] || ""}`}
                            value={r.status}
                            onChange={(e) => setStatus(r.outreach_id, e.target.value)}
                          >
                            {OUTREACH_STATUSES.map((s) => (
                              <option key={s} value={s}>
                                {s}
                              </option>
                            ))}
                          </select>
                        </td>
                        <td className="outreach-when">{fmtDate(r.sent_at)}</td>
                        <td className="outreach-when">{fmtDate(r.response_at)}</td>
                      </>
                    ) : (
                      <>
                        <td colSpan={2}>
                          <span className="outreach-notyet">not contacted</span>
                          <span className="outreach-log-actions">
                            <button
                              className="btn-save-sm"
                              onClick={() => setDialogRow(r)}
                              title="Log an outreach touch with the message you sent"
                            >
                              Log outreach
                            </button>
                          </span>
                        </td>
                        <td className="outreach-when">—</td>
                        <td className="outreach-when">—</td>
                      </>
                    )}
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>

      {cardRow && (
        <ContactCard
          contactId={cardRow.contact_id}
          jobContext={{
            title: cardRow.job_title,
            url: cardRow.job_url,
            status: cardRow.job_status,
          }}
          refreshKey={cardRefresh}
          onLogTouch={() => setDialogRow(cardRow)}
          onClose={() => setCardRow(null)}
        />
      )}

      {dialogRow && (
        <LogOutreachDialog
          contactName={dialogRow.contact_name}
          onSubmit={submitOutreach}
          onCancel={() => setDialogRow(null)}
        />
      )}
    </div>
  );
}
