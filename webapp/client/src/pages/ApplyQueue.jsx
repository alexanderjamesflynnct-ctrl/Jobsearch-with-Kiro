import { useState, useEffect, useCallback, useRef } from "react";

const API = "http://localhost:5300/api/apply-queue";

const scoreColor = (s) => (s >= 60 ? "#2e7d32" : s >= 45 ? "#f57c00" : "#78909c");

const SPIN_CSS = "@keyframes aqspin { to { transform: rotate(360deg); } }";

function Spinner({ size = 16, color = "#1a73e8" }) {
  return (
    <span
      aria-label="working"
      style={{
        display: "inline-block", width: size, height: size, boxSizing: "border-box",
        border: `2px solid ${color}33`, borderTopColor: color, borderRadius: "50%",
        animation: "aqspin 0.8s linear infinite", verticalAlign: "middle",
      }}
    />
  );
}

const S = {
  page: { padding: "16px 24px", maxWidth: "none", margin: 0 },
  bar: { display: "flex", gap: 12, alignItems: "center", flexWrap: "wrap", marginBottom: 12 },
  btn: { padding: "6px 12px", borderRadius: 6, border: "1px solid #bbb", background: "#fff", cursor: "pointer" },
  btnPrimary: { padding: "6px 12px", borderRadius: 6, border: "1px solid #1a73e8", background: "#1a73e8", color: "#fff", cursor: "pointer" },
  th: { textAlign: "left", padding: "8px 10px", borderBottom: "2px solid #ccc", background: "#f6f7f9", fontSize: 13, whiteSpace: "nowrap" },
  td: { padding: "8px 10px", borderBottom: "1px solid #e0e0e0", verticalAlign: "middle", fontSize: 14 },
  filters: { display: "flex", gap: 14, alignItems: "center", flexWrap: "wrap", padding: "8px 12px", marginBottom: 12, background: "#f6f7f9", border: "1px solid #e0e0e0", borderRadius: 6 },
  pill: (s) => ({ minWidth: 42, textAlign: "center", padding: "4px 8px", borderRadius: 14, color: "#fff", fontWeight: 700, background: scoreColor(s) }),
  meta: { color: "#666", fontSize: 13 },
  chip: { fontSize: 12, padding: "2px 8px", borderRadius: 10, background: "#eef3fd", color: "#1a56b8", whiteSpace: "nowrap" },
  log: { background: "#111", color: "#ddd", padding: 10, borderRadius: 6, fontSize: 12, maxHeight: 220, overflow: "auto", whiteSpace: "pre-wrap" },
};

// Locations can be a long list ("A; B; C; D..."). Show up to 3 lines; scroll when there are more.
function LocationCell({ value }) {
  if (!value) return "—";
  const parts = String(value).split(/\s*(?:;|\||\n)\s*/).filter(Boolean);
  const box = { width: 220, whiteSpace: "normal", overflowWrap: "anywhere" };
  if (parts.length <= 3) return <div style={box}>{parts.join("; ")}</div>;
  return (
    <div style={{ ...box, maxHeight: 62, overflowY: "auto", border: "1px solid #e0e0e0", borderRadius: 4, padding: "2px 6px" }}
         title={`${parts.length} locations`}>
      {parts.map((p, n) => <div key={n}>{p}</div>)}
    </div>
  );
}

const DEFAULT_FILTERS = { minScore: 65, workType: "any", payMinK: "", payMaxK: "", includeNoPay: true, maxAgeDays: "", pageSize: 50, excludeSources: ["workday"], company: "" };
const TIMER_KEY = "applyTimer";

const fmt = (sec) => {
  const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
  const mm = String(m).padStart(h ? 2 : 1, "0"), ss = String(s).padStart(2, "0");
  return h ? `${h}:${mm}:${ss}` : `${mm}:${ss}`;
};

const loadFilters = () => {
  try {
    const f = { ...DEFAULT_FILTERS, ...JSON.parse(localStorage.getItem("queueFilters") || "{}") };
    return f;
  } catch { return DEFAULT_FILTERS; }
};
const loadTimer = () => {
  try { return JSON.parse(localStorage.getItem(TIMER_KEY) || "null"); } catch { return null; }
};

export default function ApplyQueue({ track }) {
  const [items, setItems] = useState([]);
  const [appliedToday, setAppliedToday] = useState(0);
  const [total, setTotal] = useState(0);
  const [clearable, setClearable] = useState(0);
  const [hidden, setHidden] = useState(null);
  const [clearing, setClearing] = useState(false);
  const [filters, setFilters] = useState(loadFilters);
  const [applied, setApplied] = useState(filters); // debounced copy that drives the query
  const [page, setPage] = useState(0);
  const [run, setRun] = useState(null);
  const [error, setError] = useState("");
  const [loaded, setLoaded] = useState(false);
  const [sourceList, setSourceList] = useState([]);
  const [timer, setTimer] = useState(loadTimer);
  const [now, setNow] = useState(Date.now());
  const wasRunning = useRef(false);

  const setF = (patch) => setFilters((f) => ({ ...f, ...patch }));

  // Debounce filter edits, remember them, and go back to page 1.
  useEffect(() => {
    const t = setTimeout(() => {
      setApplied(filters);
      setPage(0);
      try { localStorage.setItem("queueFilters", JSON.stringify(filters)); } catch { /* ignore */ }
    }, 400);
    return () => clearTimeout(t);
  }, [filters]);

  // Tick once a second while a timer runs.
  useEffect(() => {
    if (!timer) return undefined;
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, [timer]);

  const saveTimerState = (t) => {
    setTimer(t);
    try { if (t) localStorage.setItem(TIMER_KEY, JSON.stringify(t)); else localStorage.removeItem(TIMER_KEY); } catch { /* ignore */ }
  };

  const pageSize = Number(applied.pageSize) || 50;

  const load = useCallback(async () => {
    try {
      const qs = new URLSearchParams({
        minScore: String(applied.minScore || 0),
        limit: String(pageSize),
        offset: String(page * pageSize),
        workType: applied.workType === "any" ? "" : applied.workType,
        includeNoPay: String(!!applied.includeNoPay),
      });
      if (applied.maxAgeDays) qs.set("maxAgeDays", String(applied.maxAgeDays));
      if (applied.payMinK !== "" && !Number.isNaN(Number(applied.payMinK))) qs.set("payMin", String(Math.round(Number(applied.payMinK) * 1000)));
      if (applied.payMaxK !== "" && !Number.isNaN(Number(applied.payMaxK))) qs.set("payMax", String(Math.round(Number(applied.payMaxK) * 1000)));
      if (track) qs.set("track", track);
      if ((applied.company || "").trim()) qs.set("company", applied.company.trim());
      if ((applied.excludeSources || []).length) qs.set("excludeSources", applied.excludeSources.join(","));
      const r = await fetch(`${API}?${qs}`);
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      const data = await r.json();
      const tot = data.total ?? (data.items || []).length;
      // If the last page emptied out (after Applied/Skip), step back one page.
      if ((data.items || []).length === 0 && page > 0 && tot > 0) { setPage(Math.max(0, Math.ceil(tot / pageSize) - 1)); return; }
      setItems(data.items || []);
      setTotal(tot);
      setClearable(data.clearable ?? 0);
      setHidden(data.filtered_out || null);
      setAppliedToday(data.applied_today || 0);
      setError("");
    } catch (e) {
      setError(`Could not load the queue (${e.message}). Is the API running on port 5300?`);
    } finally {
      setLoaded(true);
    }
  }, [track, applied, page, pageSize]);

  useEffect(() => { load(); }, [load]);

  // Sources present in the queue (for the Source filter); refresh whenever the queue reloads.
  useEffect(() => {
    (async () => {
      try {
        const r = await fetch(`${API}/sources${track ? `?track=${encodeURIComponent(track)}` : ""}`);
        if (r.ok) setSourceList(await r.json());
      } catch { /* ignore */ }
    })();
  }, [track, items.length, total]);

  // Poll the script run while it is going; reload the queue when it finishes.
  useEffect(() => {
    const poll = async () => {
      try {
        const r = await fetch(`${API}/run/status`);
        const s = await r.json();
        setRun(s);
        if (wasRunning.current && !s.running) load();
        wasRunning.current = s.running;
      } catch { /* ignore */ }
    };
    poll();
    const t = setInterval(poll, 3000);
    return () => clearInterval(t);
  }, [load]);

  const startRun = async (task) => {
    const r = await fetch(`${API}/run`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ task, days: "3" }),
    });
    if (!r.ok) {
      const e = await r.json().catch(() => ({}));
      setError(e.error || `Could not start (HTTP ${r.status})`);
    } else {
      setError("");
      wasRunning.current = true;
    }
  };

  const elapsed = timer ? Math.max(0, Math.floor((now - timer.startedAt) / 1000)) : 0;

  const saveDuration = async (t) => {
    const secs = Math.max(1, Math.floor((Date.now() - t.startedAt) / 1000));
    const r = await fetch(`http://localhost:5300/api/Kanban/${t.kanbanId}/timer`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ duration_seconds: secs }),
    });
    if (!r.ok) setError(`Could not save the time for ${t.label} (HTTP ${r.status})`);
    return secs;
  };

  const startApply = (item) => {
    if (timer) return;
    if (item.url) window.open(item.url, "_blank", "noopener");
    saveTimerState({ kanbanId: item.kanban_id, label: `${item.company} – ${item.title}`, startedAt: Date.now() });
    setNow(Date.now());
  };

  const stopTimer = async () => {
    if (!timer) return;
    await saveDuration(timer);
    saveTimerState(null);
  };

  const act = async (item, action) => {
    const mine = timer && timer.kanbanId === item.kanban_id;
    if (mine) {
      if (action === "applied") await saveDuration(timer);
      saveTimerState(null); // Skip discards the time
    }
    setItems((prev) => prev.filter((i) => i.kanban_id !== item.kanban_id)); // optimistic
    setTotal((n) => Math.max(0, n - 1));
    if (action === "applied") setAppliedToday((n) => n + 1);
    const r = await fetch(`${API}/${item.kanban_id}/${action}`, { method: "POST" });
    if (!r.ok) setError(`Could not save ${action} for ${item.company} (HTTP ${r.status})`);
    load();
  };

  const clearRest = async () => {
    const ok = window.confirm(
      `Delete the ${clearable} openings still waiting${track ? ` in the ${track} track` : ""}?\n\n` +
      "This ignores the filters above. Applied and Skipped jobs are not touched. Anything still posted comes back the next time you pull."
    );
    if (!ok) return;
    setClearing(true);
    try {
      const qs = track ? `?track=${encodeURIComponent(track)}` : "";
      const r = await fetch(`${API}/clear${qs}`, { method: "DELETE" });
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      setError("");
      await load();
    } catch (e) {
      setError(`Could not clear the queue (${e.message})`);
    } finally {
      setClearing(false);
    }
  };

  const running = !!(run && run.running);
  const taskLabel = run && run.task === "email" ? "Reading your job-alert emails" : "Searching employer job boards";
  const pages = Math.max(1, Math.ceil(total / pageSize));
  const first = total === 0 ? 0 : page * pageSize + 1;
  const last = Math.min(total, page * pageSize + items.length);

  const Pager = () => (
    <div style={{ display: "flex", gap: 8, alignItems: "center", justifyContent: "flex-end", padding: "8px 0" }}>
      <span style={S.meta}>{first}–{last} of {total}</span>
      <button style={S.btn} disabled={page === 0} onClick={() => setPage(0)}>« First</button>
      <button style={S.btn} disabled={page === 0} onClick={() => setPage((p) => Math.max(0, p - 1))}>‹ Prev</button>
      <span style={S.meta}>Page {page + 1} of {pages}</span>
      <button style={S.btn} disabled={page >= pages - 1} onClick={() => setPage((p) => p + 1)}>Next ›</button>
      <button style={S.btn} disabled={page >= pages - 1} onClick={() => setPage(pages - 1)}>Last »</button>
    </div>
  );

  return (
    <div style={S.page}>
      <style>{SPIN_CSS}</style>
      <div style={S.bar}>
        <h2 style={{ margin: 0 }}>Apply Queue</h2>
        <span style={S.meta}>{total} match your filters · {appliedToday} applied today (track: {track || "all"})</span>
        <button style={S.btn} onClick={load}>Refresh</button>
        <span style={{ flex: 1 }} />
        <button style={{ ...S.btn, borderColor: "#c62828", color: "#c62828" }} disabled={clearing || running || !!timer || clearable === 0}
                onClick={clearRest} title="End of day: delete everything still waiting (ignores filters)">
          {clearing ? <><Spinner size={12} color="#c62828" /> Clearing…</> : `Clear the rest (${clearable})`}
        </button>
        <button style={S.btnPrimary} disabled={running} onClick={() => startRun("discovery")}>
          {running && run.task === "discovery" ? <><Spinner size={12} color="#fff" /> Searching…</> : "Find jobs (employer boards)"}
        </button>
        <button style={S.btnPrimary} disabled={running} onClick={() => startRun("email")}>
          {running && run.task === "email" ? <><Spinner size={12} color="#fff" /> Reading emails…</> : "Pull alert emails"}
        </button>
      </div>

      {timer && (
        <div style={{ position: "sticky", top: 0, zIndex: 5, display: "flex", gap: 12, alignItems: "center", padding: "10px 14px", marginBottom: 10,
                      background: "#fff8e1", border: "1px solid #ffcc80", borderRadius: 6 }}>
          <b style={{ fontVariantNumeric: "tabular-nums", fontSize: 18 }}>⏱ {fmt(elapsed)}</b>
          <span style={{ flex: 1, minWidth: 0, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>Applying: {timer.label}</span>
          <button style={S.btnPrimary} onClick={stopTimer} title="Save the time and keep the job in the queue">Stop &amp; save time</button>
          <button style={S.btn} onClick={() => saveTimerState(null)} title="Throw this time away">Discard</button>
        </div>
      )}

      <div style={S.filters}>
        <label style={S.meta}>Min score{" "}
          <input type="number" min="0" max="100" value={filters.minScore} style={{ width: 60 }}
                 onChange={(e) => setF({ minScore: Number(e.target.value) || 0 })} />
        </label>
        <label style={S.meta}>Work type{" "}
          <select value={filters.workType} onChange={(e) => setF({ workType: e.target.value })}>
            <option value="any">Any</option>
            <option value="remote">Remote only</option>
            <option value="onsite">Hybrid / on-site</option>
          </select>
        </label>
        <label style={S.meta}>Posted{" "}
          <select value={filters.maxAgeDays} onChange={(e) => setF({ maxAgeDays: e.target.value })}>
            <option value="">Any time</option>
            <option value="1">Last 24 hours</option>
            <option value="2">Last 2 days</option>
            <option value="7">Last week</option>
          </select>
        </label>
        <label style={S.meta}>Pay $
          <input type="number" min="0" placeholder="min" value={filters.payMinK} style={{ width: 64, marginLeft: 4 }}
                 onChange={(e) => setF({ payMinK: e.target.value })} />
          {" – "}
          <input type="number" min="0" placeholder="max" value={filters.payMaxK} style={{ width: 64 }}
                 onChange={(e) => setF({ payMaxK: e.target.value })} /> K
        </label>
        <label style={S.meta}>
          <input type="checkbox" checked={filters.includeNoPay} onChange={(e) => setF({ includeNoPay: e.target.checked })} />{" "}
          Include jobs with no posted pay
        </label>
        <label style={S.meta}>Company{" "}
          <input type="text" placeholder="e.g. CVS" value={filters.company || ""} style={{ width: 110 }}
                 onChange={(e) => setF({ company: e.target.value })} />
        </label>
        <span style={S.meta}>Source:{" "}
          {sourceList.map(({ source, count }) => {
            const excl = (filters.excludeSources || []).includes(source);
            return (
              <label key={source || "none"} style={{ marginLeft: 6, whiteSpace: "nowrap" }}>
                <input type="checkbox" checked={!excl}
                       onChange={() => setF({ excludeSources: excl
                         ? (filters.excludeSources || []).filter((x) => x !== source)
                         : [...(filters.excludeSources || []), source] })} />{" "}
                {source || "(none)"} <span style={{ color: "#888" }}>({count})</span>
              </label>
            );
          })}
          <button style={{ ...S.btn, marginLeft: 8 }} onClick={() => setF({ excludeSources: ["workday"] })}
                  title="Show everything except Workday: what can be auto-applied">All except Workday</button>
          <button style={{ ...S.btn, marginLeft: 4 }} onClick={() => setF({ excludeSources: [] })}>All sources</button>
        </span>
        <label style={S.meta}>Per page{" "}
          <select value={filters.pageSize} onChange={(e) => setF({ pageSize: Number(e.target.value) })}>
            {[25, 50, 100, 200].map((n) => <option key={n} value={n}>{n}</option>)}
          </select>
        </label>
        <button style={S.btn} onClick={() => setFilters(DEFAULT_FILTERS)}>Reset</button>
      </div>

      {hidden && hidden.all_cards > 0 && (() => {
        const parts = [
          [hidden.score, "Min score"], [hidden.work_type, "Work type"], [hidden.age, "Posted"],
          [hidden.pay_range, "Pay range"], [hidden.no_pay, "No posted pay"], [hidden.source, "Source"],
        ].filter(([n]) => n > 0).map(([n, label]) => `${label}: ${n}`);
        const hiddenTotal = Math.max(0, hidden.all_cards - total);
        return (
          <div style={{ ...S.meta, marginBottom: 8, padding: "6px 10px", borderRadius: 6,
                        background: hiddenTotal > 0 ? "#fff8e1" : "transparent", border: hiddenTotal > 0 ? "1px solid #ffcc80" : "none" }}>
            Showing {total} of {hidden.all_cards} Searched/Found cards.
            {hiddenTotal > 0
              ? <> <b>{hiddenTotal} hidden by filters</b> ({parts.join(" · ")}; a card can fail more than one).</>
              : " No filters are hiding anything."}
          </div>
        );
      })()}

      {error && <div style={{ color: "#c62828", marginBottom: 8 }}>{error}</div>}

      {running && (
        <div style={{ display: "flex", gap: 10, alignItems: "center", padding: "10px 12px", marginBottom: 10,
                      background: "#eef3fd", border: "1px solid #c5d6f5", borderRadius: 6 }}>
          <Spinner size={18} />
          <span><b>{taskLabel}…</b> this can take a minute or two. New matches will appear here when it finishes.</span>
        </div>
      )}

      {run && (run.running || run.output) && (
        <details open={running} style={{ marginBottom: 12 }}>
          <summary style={S.meta}>
            {running ? `Running ${run.task}…` : `Last run: ${run.task} (exit ${run.exit_code})`}
          </summary>
          <pre style={S.log}>{run.output || "(no output yet)"}</pre>
        </details>
      )}

      {!loaded && !error && (
        <p style={S.meta}><Spinner size={12} /> Loading the queue…</p>
      )}

      {loaded && items.length === 0 && !error && !running && (
        <p style={S.meta}>Nothing matches these filters. Loosen them, or run “Find jobs” / “Pull alert emails”.</p>
      )}

      {items.length > 0 && (
        <>
          <Pager />
          <div style={{ overflowX: "auto" }}>
            <table style={{ width: "100%", borderCollapse: "collapse" }}>
              <thead>
                <tr>
                  <th style={S.th}>Score</th>
                  <th style={S.th}>Title</th>
                  <th style={S.th}>Company</th>
                  <th style={S.th}>Location</th>
                  <th style={S.th}>Type</th>
                  <th style={S.th}>Pay</th>
                  <th style={S.th}>Source</th>
                  <th style={S.th}>Posted</th>
                  <th style={S.th}>Resume</th>
                  <th style={S.th}>Actions</th>
                </tr>
              </thead>
              <tbody>
                {items.map((i) => {
                  const mine = timer && timer.kanbanId === i.kanban_id;
                  return (
                    <tr key={i.kanban_id} style={mine ? { background: "#fff8e1" } : undefined}>
                      <td style={S.td}><div style={S.pill(i.match_score)} title="Match score">{Math.round(i.match_score)}</div><div style={{ fontSize: 11, color: "#78909c", textAlign: "center", marginTop: 3 }} title="Job ID (kanban card id)">#{i.kanban_id}</div></td>
                      <td style={{ ...S.td, fontWeight: 600, minWidth: 200 }}>{i.title}</td>
                      <td style={S.td}>{i.company}</td>
                      <td style={{ ...S.td, ...S.meta }}><LocationCell value={i.location} /></td>
                      <td style={S.td}>{i.work_type || "—"}</td>
                      <td style={{ ...S.td, whiteSpace: "nowrap" }}>{i.salary || "—"}</td>
                      <td style={{ ...S.td, ...S.meta }}>{i.source || "?"}</td>
                      <td style={{ ...S.td, ...S.meta, whiteSpace: "nowrap" }}>{i.date_posted || "—"}</td>
                      <td style={S.td}>{i.resume_version ? <span style={S.chip}>{i.resume_version}</span> : "—"}</td>
                      <td style={{ ...S.td, whiteSpace: "nowrap" }}>
                        {mine ? (
                          <>
                            <b style={{ marginRight: 8, fontVariantNumeric: "tabular-nums" }}>⏱ {fmt(elapsed)}</b>
                            <button style={S.btnPrimary} onClick={stopTimer}>Stop</button>{" "}
                          </>
                        ) : (
                          <button style={S.btn} disabled={!!timer} onClick={() => startApply(i)}
                                  title={timer ? "Stop the running timer first" : "Open the posting and start the clock"}>Start</button>
                        )}{" "}
                        <button style={{ ...S.btn, borderColor: "#2e7d32", color: "#2e7d32" }} onClick={() => act(i, "applied")}>Applied</button>{" "}
                        <button style={S.btn} onClick={() => act(i, "skip")}>Skip</button>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <Pager />
        </>
      )}
    </div>
  );
}
