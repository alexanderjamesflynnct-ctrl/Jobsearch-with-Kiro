import { useState, useEffect, useCallback } from "react";

const API = "http://localhost:5300/api/EmailReview";

const CLASS_LABELS = {
  rejection: "Rejection",
  no_longer_accepting: "No longer accepting",
  interview: "Interview",
  acknowledgment: "Acknowledgment",
  recruiter_outreach: "Recruiter outreach",
  unclassified: "Unclassified",
};

const CLASS_CLASS = {
  rejection: "er-cls-rejection",
  no_longer_accepting: "er-cls-rejection",
  interview: "er-cls-interview",
  acknowledgment: "er-cls-ack",
  recruiter_outreach: "er-cls-recruiter",
  unclassified: "er-cls-unclassified",
};

function fmtDate(iso) {
  if (!iso) return "";
  return iso.replace("T", " ").replace("Z", "");
}

/**
 * Email Review tab: triage Gmail-ingested emails. Auto-classify/match is only a
 * suggestion — the operator confirms every kanban change here. Per email you can:
 * apply an outcome to the matched job, reassign the matched job, or dismiss as
 * irrelevant. Nothing touches the pipeline without an explicit click.
 */
export default function EmailReview() {
  const [statusView, setStatusView] = useState("pending"); // pending | resolved | irrelevant
  const [emails, setEmails] = useState([]);
  const [counts, setCounts] = useState({});
  const [loading, setLoading] = useState(true);
  const [expanded, setExpanded] = useState(null); // email id whose body/search is open
  const [jobQuery, setJobQuery] = useState("");
  const [jobResults, setJobResults] = useState([]);
  const [bodies, setBodies] = useState({}); // email id -> { loading } | { text } | { error }

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [eRes, cRes] = await Promise.all([
        fetch(`${API}?status=${statusView}`),
        fetch(`${API}/counts`),
      ]);
      setEmails(eRes.ok ? await eRes.json() : []);
      const cRows = cRes.ok ? await cRes.json() : [];
      const map = {};
      cRows.forEach((r) => (map[r.review_status] = r.n));
      setCounts(map);
    } finally {
      setLoading(false);
    }
  }, [statusView]);

  useEffect(() => {
    load();
  }, [load]);

  const markIrrelevant = async (id) => {
    await fetch(`${API}/${id}/irrelevant`, { method: "PATCH" });
    load();
  };

  const reopen = async (id) => {
    await fetch(`${API}/${id}/reopen`, { method: "PATCH" });
    load();
  };

  const applyOutcome = async (email, outcome) => {
    const label = outcome === "interview" ? "Interviewed" : "Failed";
    const jobName = email.matched_company || "(matched job)";
    if (
      !window.confirm(
        `Apply "${outcome}" to ${jobName}? This sets its pipeline status to ${label}.`,
      )
    )
      return;
    const res = await fetch(`${API}/${email.id}/apply`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ outcome }),
    });
    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      alert(`Could not apply: ${err.error || res.status}`);
      return;
    }
    load();
  };

  const searchJobs = async (q) => {
    setJobQuery(q);
    const res = await fetch(`${API}/jobs?q=${encodeURIComponent(q)}`);
    setJobResults(res.ok ? await res.json() : []);
  };

  const assignJob = async (emailId, jobListingId) => {
    await fetch(`${API}/${emailId}/match`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ job_listing_id: jobListingId }),
    });
    setJobResults([]);
    setJobQuery("");
    load();
  };

  // Bodies are not in the list payload: fetched when a row is expanded, cached per email id.
  const loadBody = async (id) => {
    if (bodies[id] !== undefined) return;
    setBodies((prev) => ({ ...prev, [id]: { loading: true } }));
    try {
      const res = await fetch(`${API}/${id}/body`);
      const data = res.ok ? await res.json() : null;
      setBodies((prev) => ({
        ...prev,
        [id]: data ? { text: data.body_text || "" } : { error: true },
      }));
    } catch {
      setBodies((prev) => ({ ...prev, [id]: { error: true } }));
    }
  };

  const toggle = (id) => {
    const opening = expanded !== id;
    setExpanded(opening ? id : null);
    setJobResults([]);
    setJobQuery("");
    if (opening) loadBody(id);
  };

  if (loading) return <div className="loading">Loading emails...</div>;

  return (
    <div className="er-page">
      <div className="er-header">
        <h2>Email Review</h2>
        <div className="outreach-seg" role="group" aria-label="Review status">
          {["pending", "resolved", "irrelevant"].map((s) => (
            <button
              key={s}
              className={statusView === s ? "seg-btn seg-active" : "seg-btn"}
              onClick={() => setStatusView(s)}
            >
              {s} ({counts[s] || 0})
            </button>
          ))}
        </div>
        <span className="kanban-total">{emails.length} shown</span>
      </div>

      <p className="er-note">
        Suggestions from auto-classification are shown, but nothing changes your
        pipeline until you click an action. Verify the matched job before applying.
      </p>

      {emails.length === 0 ? (
        <div className="kanban-history-empty">No emails in "{statusView}".</div>
      ) : (
        <div className="er-list">
          {emails.map((e) => (
            <div key={e.id} className="er-item">
              <div className="er-item-top" onClick={() => toggle(e.id)}>
                <span className={`er-cls ${CLASS_CLASS[e.classification] || ""}`}>
                  {CLASS_LABELS[e.classification] || e.classification}
                </span>
                <span className="er-subject">{e.subject || "(no subject)"}</span>
                <span className="er-from">{e.from_name || e.from_addr}</span>
                <span className="er-date">{fmtDate(e.received_at)}</span>
              </div>

              <div className="er-match-line">
                {e.matched_job_id ? (
                  <span>
                    Suggested match:{" "}
                    <strong>{e.matched_company || "(company)"}</strong>
                    {e.matched_title ? ` — ${e.matched_title}` : ""}
                    {e.matched_job_status ? ` [${e.matched_job_status}]` : ""}
                  </span>
                ) : (
                  <span className="er-nomatch">No matched job</span>
                )}
              </div>

              {expanded === e.id && (
                <div className="er-body-box">
                  {e.snippet && <div className="er-snippet">{e.snippet}</div>}
                  {bodies[e.id]?.loading && (
                    <div className="er-body">Loading message...</div>
                  )}
                  {bodies[e.id]?.error && (
                    <div className="er-body">Could not load the message body.</div>
                  )}
                  {bodies[e.id]?.text && (
                    <div className="er-body">{bodies[e.id].text.slice(0, 4000)}</div>
                  )}

                  {/* Reassign the matched job */}
                  <div className="er-assign">
                    <label className="kanban-move-label">Match to job</label>
                    <input
                      className="kanban-note-input"
                      type="text"
                      placeholder="Search company or title..."
                      value={jobQuery}
                      onChange={(ev) => searchJobs(ev.target.value)}
                    />
                    {jobResults.length > 0 && (
                      <div className="er-job-results">
                        {jobResults.map((j) => (
                          <div
                            key={j.id}
                            className="er-job-result"
                            onClick={() => assignJob(e.id, j.id)}
                          >
                            <strong>{j.company}</strong> — {j.title}
                            {j.job_status ? ` [${j.job_status}]` : ""}
                          </div>
                        ))}
                      </div>
                    )}
                    {e.matched_job_id && (
                      <button
                        className="btn-cancel-sm"
                        onClick={() => assignJob(e.id, "")}
                      >
                        Clear match
                      </button>
                    )}
                  </div>
                </div>
              )}

              {/* Actions */}
              <div className="er-actions">
                {statusView === "pending" ? (
                  <>
                    <button
                      className="btn-run er-act-reject"
                      disabled={!e.matched_job_id}
                      title={
                        e.matched_job_id
                          ? "Set matched job to Failed / Rejected by Employer"
                          : "Assign a job first"
                      }
                      onClick={() => applyOutcome(e, "rejection")}
                    >
                      Rejection → Failed
                    </button>
                    <button
                      className="btn-run er-act-interview"
                      disabled={!e.matched_job_id}
                      title={
                        e.matched_job_id
                          ? "Set matched job to Interviewed"
                          : "Assign a job first"
                      }
                      onClick={() => applyOutcome(e, "interview")}
                    >
                      Interview → Interviewed
                    </button>
                    <button
                      className="btn-cancel-sm"
                      onClick={() => markIrrelevant(e.id)}
                    >
                      Irrelevant
                    </button>
                  </>
                ) : (
                  <button className="btn-save-sm" onClick={() => reopen(e.id)}>
                    Reopen
                  </button>
                )}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
