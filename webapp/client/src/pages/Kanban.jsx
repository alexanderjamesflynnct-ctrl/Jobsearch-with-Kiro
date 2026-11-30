import { useState, useEffect, useCallback, useRef, memo } from "react";
import { anonymize as anonFn } from "../utils/anonymize";
import ContactsPanel from "../components/ContactsPanel";

// Updated to the new Controller base path
const API = "http://localhost:5300/api/Kanban";
const JOBS_API = "http://localhost:5300/api/Jobs";

const LANES = [
  "Searched/Found",
  "Researching",
  "Applied",
  "Interviewed",
  "Accepted Job",
  "Failed",
  "Skipped",
];

const LANE_COLORS = {
  "Searched/Found": "#1a73e8",
  Researching: "#7b1fa2",
  Applied: "#f57c00",
  Interviewed: "#0288d1",
  "Accepted Job": "#2e7d32",
  Failed: "#c62828",
  Skipped: "#757575",
};

const FAIL_TYPES = [
  "Rejected By Me",
  "Not Heard Back (30d)",
  "Application Error",
  "Rejected by Employer",
  "No Longer Accepting Applications",
];

const Card = memo(function Card({ card, onMove, onSave, onDragStart, anonymize }) {
  const [expanded, setExpanded] = useState(false);
  const [maximized, setMaximized] = useState(false);
  const [newNote, setNewNote] = useState("");
  const [saving, setSaving] = useState(false);
  const [notes, setNotes] = useState([]);
  const [notesLoaded, setNotesLoaded] = useState(false);
  const [showHistory, setShowHistory] = useState(false);
  const [history, setHistory] = useState([]);
  const [loadingHist, setLoadingHist] = useState(false);
  const [timerRunning, setTimerRunning] = useState(false);
  const [elapsed, setElapsed] = useState(0);
  const [timers, setTimers] = useState([]);
  const timerRef = useRef(null);

  const loadNotes = async () => {
    const res = await fetch(`${API}/${card.id}/notes`);
    setNotes(await res.json());
    setNotesLoaded(true);
  };

  const handleExpand = () => {
    const next = !expanded;
    setExpanded(next);
    if (next && !notesLoaded) loadNotes();
  };

  const saveNote = async () => {
    if (!newNote.trim()) return;
    setSaving(true);
    await fetch(`${API}/${card.id}/notes`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ note: newNote.trim() }),
    });
    setNewNote("");
    setSaving(false);
    setExpanded(false);
    loadNotes();
    onSave();
  };

  const deleteNote = async (noteId) => {
    // Matches the C# [HttpDelete("notes/{noteId:int}")]
    await fetch(`${API}/notes/${noteId}`, { method: "DELETE" });
    loadNotes();
  };

  const loadHistory = async (e) => {
    e.stopPropagation();
    setShowHistory((h) => {
      if (!h) {
        setLoadingHist(true);
        fetch(`${API}/${card.id}/history`)
          .then((r) => r.json())
          .then((data) => {
            setHistory(data);
            setLoadingHist(false);
          });
      }
      return !h;
    });
  };

  const co = (name) => (anonymize ? anonFn(name) : name);

  const setActive = async (e) => {
    e.stopPropagation();
    await fetch(`${API}/${card.id}/active`, { method: "POST" });
    if (!card.is_active) {
      setExpanded(true);
      if (!notesLoaded) loadNotes();
      loadTimers();
    }
    onSave();
  };

  const startTimer = (e) => {
    e.stopPropagation();
    setTimerRunning(true);
    setElapsed(0);
    const start = Date.now();
    clearInterval(timerRef.current);
    timerRef.current = setInterval(() => {
      setElapsed(Math.floor((Date.now() - start) / 1000));
    }, 1000);
  };

  const stopTimer = async (e) => {
    e.stopPropagation();
    clearInterval(timerRef.current);
    setTimerRunning(false);
    const duration = elapsed;
    if (duration > 0) {
      await fetch(`${API}/${card.id}/timer`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ duration_seconds: duration }),
      });
      loadTimers();
    }
    setElapsed(0);
  };

  const loadTimers = async () => {
    const res = await fetch(`${API}/${card.id}/timers`);
    setTimers(await res.json());
  };

  const formatDuration = (secs) => {
    const m = Math.floor(secs / 60);
    const s = secs % 60;
    return `${m}:${s.toString().padStart(2, "0")}`;
  };

  const deleteCard = async (e) => {
    e.stopPropagation();
    if (!window.confirm(`Delete "${card.title}"?`)) return;
    // Points to the new JobsController route
    await fetch(`${JOBS_API}/${encodeURIComponent(card.job_listing_id)}`, {
      method: "DELETE",
    });
    onSave();
  };

  const setFailType = async (failType) => {
    await fetch(`${API}/${card.id}/fail-type`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ fail_type: failType }),
    });
    onSave();
  };

  const currentIdx = LANES.indexOf(card.status);

  const toggleMaximize = (e) => {
    e.stopPropagation();
    const next = !maximized;
    setMaximized(next);
    if (next) {
      // Maximizing implies expanded; make sure the body content is loaded.
      setExpanded(true);
      if (!notesLoaded) loadNotes();
    }
  };

  const cardInner = (
    <div
      className={`kanban-card ${expanded ? "kanban-card-expanded" : ""} ${card.is_active ? "kanban-card-active" : ""} ${maximized ? "kanban-card-maximized" : ""}`}
      draggable={!maximized}
      onDragStart={(e) => {
        onDragStart(card.id);
        e.dataTransfer.effectAllowed = "move";
        e.dataTransfer.setData("text/plain", String(card.id));
      }}
    >
      <div className="kanban-card-header" onClick={handleExpand}>
        <button
          className="kanban-maximize-btn"
          onClick={toggleMaximize}
          title={maximized ? "Restore" : "Expand to full page"}
        >
          {maximized ? "🗗" : "⛶"}
        </button>
        <div className="kanban-card-title">{card.title}</div>
        <div className="kanban-card-company">{co(card.company)}</div>
        <div className="kanban-card-meta">
          {card.location && <span className="kanban-card-location" title={card.location}>{card.location}</span>}
          {card.salary && <span className="kanban-salary">{card.salary}</span>}
        </div>
        <div className="kanban-card-badges">
          {card.source && (
            <span className={`badge badge-${card.source}`}>{card.source}</span>
          )}
          {card.is_remote && (
            <span
              className={`badge-remote badge-remote-${card.is_remote.toLowerCase().replace("-", "")}`}
            >
              {card.is_remote}
            </span>
          )}
          {card.fail_type && (
            <span className="badge-fail-type">{card.fail_type}</span>
          )}
          {card.contact_count > 0 && (
            <span className="kanban-contact-badge" title="Has hiring contact(s)">
              👤 {card.contact_count}
            </span>
          )}
          {card.url && (
            <a
              href={card.url}
              target="_blank"
              rel="noreferrer"
              className="kanban-tile-link"
              onClick={(e) => e.stopPropagation()}
            >
              View →
            </a>
          )}
          {card.status === "Searched/Found" && (
            <button
              className={`kanban-active-btn ${card.is_active ? "kanban-active-btn-on" : ""}`}
              onClick={setActive}
              title={card.is_active ? "Deselect" : "Mark as focus"}
            >
              {card.is_active ? "★" : "☆"}
            </button>
          )}
          {card.status === "Searched/Found" && (
            <button
              className="kanban-delete-btn"
              onClick={deleteCard}
              title="Delete this job"
            >
              ✕
            </button>
          )}
        </div>
      </div>

      {expanded && (
        <div className="kanban-card-body">
          <div className="kanban-card-actions">
            <button className="kanban-history-btn" onClick={loadHistory}>
              🕐 {showHistory ? "Hide History" : "History"}
            </button>
          </div>

          {showHistory && (
            <div className="kanban-history">
              {loadingHist ? (
                <div className="kanban-history-empty">Loading...</div>
              ) : history.length === 0 ? (
                <div className="kanban-history-empty">
                  No moves recorded yet.
                </div>
              ) : (
                <div className="kanban-history-list">
                  {history.map((h, i) => (
                    <div key={i} className="kanban-history-entry">
                      <div className="kanban-history-move">
                        <span className="kanban-history-from">
                          {h.from_status || "—"}
                        </span>
                        <span className="kanban-history-arrow">→</span>
                        <span className="kanban-history-to">{h.to_status}</span>
                      </div>
                      <div className="kanban-history-when">
                        {h.changed_at.replace("T", " ").replace("Z", " UTC")}
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {card.status === "Searched/Found" && (
            <div className="kanban-stopwatch">
              <div className="kanban-stopwatch-header">
                <span className="kanban-move-label">Application Timer</span>
                <span className="kanban-stopwatch-display">
                  {formatDuration(elapsed)}
                </span>
              </div>
              <div className="kanban-stopwatch-controls">
                {!timerRunning ? (
                  <button className="btn-timer-start" onClick={startTimer}>
                    ▶ Start
                  </button>
                ) : (
                  <button className="btn-timer-stop" onClick={stopTimer}>
                    ⏹ Stop & Save
                  </button>
                )}
              </div>
              {timers.length > 0 && (
                <div className="kanban-timers-list">
                  {timers.map((t) => (
                    <div key={t.id} className="kanban-timer-entry">
                      <span className="kanban-timer-duration">
                        {formatDuration(t.duration_seconds)}
                      </span>
                      <span className="kanban-timer-date">
                        {t.created_at.replace("T", " ").replace("Z", " UTC")}
                      </span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {card.status === "Failed" && (
            <div className="kanban-move">
              <label className="kanban-move-label">Fail Type:</label>
              <select
                className="kanban-move-select"
                value={card.fail_type || ""}
                onChange={(e) => setFailType(e.target.value)}
              >
                <option value="">Select...</option>
                {FAIL_TYPES.map((t) => (
                  <option key={t} value={t}>
                    {t}
                  </option>
                ))}
              </select>
            </div>
          )}

          <div className="kanban-move">
            <label className="kanban-move-label">Move to:</label>
            <select
              className="kanban-move-select"
              value=""
              onChange={(e) =>
                e.target.value && onMove(card.id, e.target.value)
              }
            >
              <option value="">Select lane...</option>
              {LANES.filter((_, i) => i !== currentIdx).map((lane) => (
                <option key={lane} value={lane}>
                  {lane}
                </option>
              ))}
            </select>
          </div>

          <div className="kanban-notes">
            <div className="kanban-notes-header">
              <span className="kanban-move-label">Notes</span>
              <span className="kanban-notes-count">{notes.length}</span>
            </div>
            {notes.length > 0 && (
              <div className="kanban-notes-feed">
                {notes.map((n) => (
                  <div key={n.id} className="kanban-note-entry">
                    <div className="kanban-note-text">{n.note}</div>
                    <div className="kanban-note-footer">
                      <span className="kanban-note-time">
                        {n.created_at.replace("T", " ").replace("Z", " UTC")}
                      </span>
                      <button
                        className="kanban-note-delete"
                        onClick={() => deleteNote(n.id)}
                      >
                        ✕
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}
            <textarea
              className="kanban-note-input"
              value={newNote}
              onChange={(e) => setNewNote(e.target.value)}
              rows={2}
              placeholder="Add a note..."
            />
            <button
              className="btn-save-sm"
              onClick={saveNote}
              disabled={saving || !newNote.trim()}
            >
              {saving ? "Saving..." : "Add Note"}
            </button>
          </div>

          <ContactsPanel
            jobListingId={card.job_listing_id}
            company={card.company}
          />
        </div>
      )}
    </div>
  );

  if (maximized) {
    return (
      <div
        className="kanban-card-overlay"
        onClick={() => setMaximized(false)}
      >
        <div
          className="kanban-card-overlay-inner"
          onClick={(e) => e.stopPropagation()}
        >
          {cardInner}
        </div>
      </div>
    );
  }

  return cardInner;
});

function FailTypeDialog({ onConfirm, onCancel }) {
  const [selected, setSelected] = useState("");
  return (
    <div className="fail-dialog-overlay" onClick={onCancel}>
      <div className="fail-dialog" onClick={(e) => e.stopPropagation()}>
        <h3>Move to Failed</h3>
        <p>Select the reason this application failed:</p>
        <div className="fail-dialog-options">
          {FAIL_TYPES.map((t) => (
            <label
              key={t}
              className={`fail-dialog-option ${selected === t ? "selected" : ""}`}
            >
              <input
                type="radio"
                name="fail_type"
                value={t}
                checked={selected === t}
                onChange={() => setSelected(t)}
              />
              {t}
            </label>
          ))}
        </div>
        <div className="fail-dialog-actions">
          <button
            className="btn-run"
            onClick={() => selected && onConfirm(selected)}
            disabled={!selected}
          >
            Confirm
          </button>
          <button className="btn-cancel-sm" onClick={onCancel}>
            Cancel
          </button>
        </div>
      </div>
    </div>
  );
}

export default function Kanban({ anonymize, track }) {
  const [cards, setCards] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [search, setSearch] = useState("");
  const [onlyWithContacts, setOnlyWithContacts] = useState(false);
  const dragCardId = useRef(null);
  const [dragOverLane, setDragOverLane] = useState(null);
  const boardRef = useRef(null);
  const headersRef = useRef(null);

  const syncScroll = (e) => {
    if (headersRef.current) headersRef.current.scrollLeft = e.target.scrollLeft;
  };

  const fetchCards = useCallback(async () => {
    try {
      const res = await fetch(`${API}?track=${encodeURIComponent(track || "Core")}`);
      setCards(await res.json());
    } catch {
      setError("Could not reach API.");
    } finally {
      setLoading(false);
    }
  }, [track]);

  useEffect(() => {
    fetchCards();
  }, [fetchCards]);

  const [failDialog, setFailDialog] = useState(null);

  // Optimistic move: update the card locally at once, persist in the background,
  // and only re-fetch the board if the server rejects the change. (Previously every
  // move awaited the PATCH calls and then re-downloaded all cards.)
  const moveCard = useCallback(async (id, status, failType = null) => {
    const now = new Date().toISOString().replace(/\.\d+Z$/, "Z");
    setCards((prev) =>
      prev.map((c) =>
        c.id === id
          ? { ...c, status, updated_at: now, ...(failType ? { fail_type: failType } : {}) }
          : c
      )
    );
    try {
      const patch = (path, body) =>
        fetch(`${API}/${id}/${path}`, {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        });
      const r1 = await patch("status", { status });
      if (!r1.ok) throw new Error("status update failed");
      if (failType) {
        const r2 = await patch("fail-type", { fail_type: failType });
        if (!r2.ok) throw new Error("fail-type update failed");
      }
    } catch {
      setError("Move failed - reloading board.");
      fetchCards();
    }
  }, [fetchCards]);

  const handleDrop = async (lane) => {
    if (dragCardId.current && lane) {
      const card = cards.find((c) => c.id === dragCardId.current);
      if (card && card.status !== lane) {
        if (lane === "Failed") {
          setFailDialog({ id: dragCardId.current, lane });
        } else {
          await moveCard(dragCardId.current, lane);
        }
      }
    }
    dragCardId.current = null;
    setDragOverLane(null);
  };

  const handleMoveCard = useCallback(async (id, lane) => {
    if (lane === "Failed") {
      setFailDialog({ id, lane });
    } else {
      await moveCard(id, lane);
    }
  }, [moveCard]);

  const handleDragStart = useCallback((id) => {
    dragCardId.current = id;
  }, []);

  // Render at most this many cards per lane (the board holds thousands of
  // Searched/Found cards); "Show more" raises the cap for that lane.
  const LANE_PAGE = 75;
  const [laneLimit, setLaneLimit] = useState({});

  const filtered = cards.filter((c) => {
    if (
      search &&
      !c.title?.toLowerCase().includes(search.toLowerCase()) &&
      !c.company?.toLowerCase().includes(search.toLowerCase())
    ) {
      return false;
    }
    if (onlyWithContacts && !(c.contact_count > 0)) {
      return false;
    }
    return true;
  });

  const byLane = (lane) => filtered.filter((c) => c.status === lane);
  const withContactsCount = cards.filter((c) => c.contact_count > 0).length;

  if (loading) return <div className="loading">Loading Kanban board...</div>;

  return (
    <div className="kanban-page">
      <div className="kanban-header">
        <div className="kanban-header-top">
          <h2>Job Pipeline</h2>
          <input
            className="kanban-search"
            type="text"
            placeholder="Filter by title or company..."
            value={search}
            onChange={(e) => setSearch(e.target.value)}
          />
          <label className="kanban-contacts-filter" title="Show only jobs that have a hiring contact">
            <input
              type="checkbox"
              checked={onlyWithContacts}
              onChange={(e) => setOnlyWithContacts(e.target.checked)}
            />
            Has contacts ({withContactsCount})
          </label>
          <span className="kanban-total">{cards.length} total jobs</span>
        </div>
        <div className="kanban-lane-headers-row" ref={headersRef}>
          {LANES.map((lane) => (
            <div
              key={lane}
              className="kanban-lane-header"
              style={{ borderTopColor: LANE_COLORS[lane] }}
            >
              <span className="kanban-lane-title">{lane}</span>
              <span className="kanban-lane-count">{byLane(lane).length}</span>
            </div>
          ))}
        </div>
      </div>

      {error && <div className="msg error">{error}</div>}

      <div className="kanban-board" ref={boardRef} onScroll={syncScroll}>
        {LANES.map((lane) => (
          <div
            key={lane}
            className={`kanban-lane ${dragOverLane === lane ? "kanban-lane-drag-over" : ""}`}
            onDragOver={(e) => {
              e.preventDefault();
              e.stopPropagation();
              setDragOverLane(lane);
            }}
            onDragEnter={(e) => {
              e.preventDefault();
              setDragOverLane(lane);
            }}
            onDragLeave={(e) => {
              if (!e.currentTarget.contains(e.relatedTarget))
                setDragOverLane(null);
            }}
            onDrop={(e) => {
              e.preventDefault();
              handleDrop(lane);
            }}
          >
            <div className="kanban-lane-body">
              {byLane(lane).length === 0 ? (
                <div className="kanban-empty">Drop here</div>
              ) : (
                <>
                  {byLane(lane)
                    .slice(0, laneLimit[lane] || LANE_PAGE)
                    .map((card) => (
                      <Card
                        key={card.id}
                        card={card}
                        onMove={handleMoveCard}
                        onSave={fetchCards}
                        onDragStart={handleDragStart}
                        anonymize={anonymize}
                      />
                    ))}
                  {byLane(lane).length > (laneLimit[lane] || LANE_PAGE) && (
                    <button
                      className="kanban-show-more"
                      onClick={() =>
                        setLaneLimit((l) => ({ ...l, [lane]: (l[lane] || LANE_PAGE) + LANE_PAGE }))
                      }
                    >
                      Show more ({byLane(lane).length - (laneLimit[lane] || LANE_PAGE)} hidden)
                    </button>
                  )}
                </>
              )}
            </div>
          </div>
        ))}
      </div>

      {failDialog && (
        <FailTypeDialog
          onConfirm={async (ft) => {
            await moveCard(failDialog.id, failDialog.lane, ft);
            setFailDialog(null);
          }}
          onCancel={() => setFailDialog(null)}
        />
      )}
    </div>
  );
}
