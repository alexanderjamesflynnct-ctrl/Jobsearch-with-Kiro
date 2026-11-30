import { useState, useEffect } from "react";
import WeeklyDrilldown from "../components/WeeklyDrilldown";
import TopDaysDrilldown from "../components/TopDaysDrilldown";
import { mondayTickIndices } from "../utils/chartTicks";

const API = "http://localhost:5300/api/analytics";

const S = {
  page: { padding: "16px 24px" },
  bar: { display: "flex", gap: 14, alignItems: "center", flexWrap: "wrap", marginBottom: 14 },
  meta: { color: "#666", fontSize: 13 },
  cards: { display: "grid", gridTemplateColumns: "repeat(auto-fill, minmax(150px, 1fr))", gap: 10, marginBottom: 18 },
  card: { border: "1px solid #e0e0e0", borderRadius: 8, padding: "10px 12px", background: "#fff" },
  cardVal: { fontSize: 26, fontWeight: 700, lineHeight: 1.1 },
  cardLabel: { color: "#666", fontSize: 12, marginTop: 2 },
  grid: { display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(300px, 1fr))", gap: 16, marginBottom: 18 },
  panel: { border: "1px solid #e0e0e0", borderRadius: 8, padding: 12, background: "#fff" },
  h3: { margin: "0 0 8px", fontSize: 15 },
  th: { textAlign: "left", padding: "6px 8px", borderBottom: "2px solid #ccc", background: "#f6f7f9", fontSize: 13, whiteSpace: "nowrap" },
  td: { padding: "6px 8px", borderBottom: "1px solid #eee", fontSize: 13, verticalAlign: "top" },
};

const fmtDur = (sec) => {
  if (sec == null) return "—";
  const m = Math.floor(sec / 60), s = Math.round(sec % 60);
  return m >= 60 ? `${Math.floor(m / 60)}h ${m % 60}m` : `${m}:${String(s).padStart(2, "0")}`;
};

function Stat({ value, label, title, onClick }) {
  return (
    <div style={{ ...S.card, cursor: onClick ? "pointer" : undefined }} title={title} onClick={onClick}>
      <div style={S.cardVal}>{value}</div>
      <div style={S.cardLabel}>{label}</div>
    </div>
  );
}

function BarList({ title, rows, color = "#1a73e8", valueKey = "count", labelKey = "name", empty = "No data yet" }) {
  const max = Math.max(1, ...rows.map((r) => r[valueKey]));
  return (
    <div style={S.panel}>
      <h3 style={S.h3}>{title}</h3>
      {rows.length === 0 && <div style={S.meta}>{empty}</div>}
      {rows.map((r) => (
        <div key={r[labelKey]} style={{ display: "flex", alignItems: "center", gap: 8, margin: "4px 0", fontSize: 13 }}>
          <span style={{ width: 130, overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }} title={r[labelKey]}>{r[labelKey]}</span>
          <div style={{ flex: 1, background: "#f0f2f5", borderRadius: 4, height: 14 }}>
            <div style={{ width: `${(r[valueKey] / max) * 100}%`, background: color, height: 14, borderRadius: 4 }} />
          </div>
          <b style={{ width: 34, textAlign: "right" }}>{r[valueKey]}</b>
        </div>
      ))}
    </div>
  );
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const WEEKDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
// "2026-11-04" -> parts without time-zone surprises
const parseDay = (iso) => { const [y, m, d] = iso.split("-").map(Number); return { y, m, d, dow: new Date(Date.UTC(y, m - 1, d)).getUTCDay() }; };
const shortDay = (iso) => { const p = parseDay(iso); return `${MONTHS[p.m - 1]} ${p.d}`; };
const longDay = (iso) => { const p = parseDay(iso); return `${WEEKDAYS[p.dow]}, ${MONTHS[p.m - 1]} ${p.d}, ${p.y}`; };

const STREAK_TIP = "Mon-Fri; weekend applications count on Friday";
const streakRange = (s) => {
  const a = parseDay(s.start), b = parseDay(s.end);
  const f = (p, year) => `${MONTHS[p.m - 1]} ${p.d}${year ? `, ${p.y}` : ""}`;
  const withYear = a.y !== b.y;
  return `${f(a, withYear)} - ${f(b, withYear)}`;
};

function DayChart({ data }) {
  const [hover, setHover] = useState(null);
  const max = Math.max(1, ...data.map((d) => d.count));
  // Round the top of the scale up to a tidy number for the gridlines.
  const top = max <= 4 ? max : Math.ceil(max / 5) * 5;
  const W = 640, H = 130, L = 30, R = 6, T = 8, B = 22;
  const plotW = W - L - R, plotH = H - T - B;
  const bw = plotW / Math.max(1, data.length);
  const y = (v) => T + plotH - (v / top) * plotH;
  // Weekday bars only; every x label is a Monday (see utils/chartTicks.js).
  const ticks = mondayTickIndices(data.map((d) => d.date), plotW);
  const grid = top <= 4 ? Array.from({ length: top + 1 }, (_, i) => i) : [0, top / 2, top];
  const h = hover != null ? data[hover] : null;
  const total = data.reduce((a, d) => a + d.count, 0);
  return (
    <div style={{ ...S.panel, position: "relative" }}>
      <h3 style={S.h3}>Applications per day <span style={{ ...S.meta, fontWeight: 400 }}>({total} in this period)</span></h3>
      <svg viewBox={`0 0 ${W} ${H}`} style={{ width: "100%", height: "auto", display: "block" }} role="img" aria-label="Applications per day"
           onMouseLeave={() => setHover(null)}>
        {grid.map((g) => (
          <g key={g}>
            <line x1={L} x2={W - R} y1={y(g)} y2={y(g)} stroke={g === 0 ? "#bbb" : "#eee"} />
            <text x={L - 4} y={y(g) + 3} fontSize="9" fill="#666" textAnchor="end">{Number.isInteger(g) ? g : g.toFixed(1)}</text>
          </g>
        ))}
        {data.map((d, i) => (
          <rect key={d.date} x={L + i * bw + 1} y={y(d.count)} width={Math.max(1, bw - 2)} height={(d.count / top) * plotH}
                fill={hover === i ? "#0b57d0" : "#1a73e8"} rx="2" />
        ))}
        {ticks.map((i) => (
          <g key={i}>
            <line x1={L + i * bw + bw / 2} x2={L + i * bw + bw / 2} y1={T + plotH} y2={T + plotH + 4} stroke="#999" />
            <text x={L + i * bw + bw / 2} y={H - 6} fontSize="9.5" fill="#555"
                  textAnchor={L + i * bw + bw / 2 - 16 < 0 ? "start" : L + i * bw + bw / 2 + 16 > W ? "end" : "middle"}>{shortDay(data[i].date)}</text>
          </g>
        ))}
        {/* full-height hit areas so thin or empty days can still be hovered */}
        {data.map((d, i) => (
          <rect key={`h${d.date}`} x={L + i * bw} y={T} width={bw} height={plotH} fill="transparent"
                onMouseEnter={() => setHover(i)} onMouseMove={() => setHover(i)} />
        ))}
      </svg>
      {h && (
        <div style={{
          position: "absolute", top: 34, pointerEvents: "none", whiteSpace: "nowrap",
          left: `${Math.min(86, Math.max(2, ((L + hover * bw + bw / 2) / W) * 100 - 6))}%`,
          background: "#222", color: "#fff", borderRadius: 6, padding: "5px 9px", fontSize: 12, boxShadow: "0 2px 6px rgba(0,0,0,.25)",
        }}>
          <div style={{ fontWeight: 600 }}>{longDay(h.date)}</div>
          <div>{h.count} application{h.count === 1 ? "" : "s"}{h.weekend_count > 0 ? ` (incl. ${h.weekend_count} from weekend)` : ""}</div>
        </div>
      )}
    </div>
  );
}

export default function Analytics({ track }) {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");
  const [company, setCompany] = useState("");
  const [showWeeks, setShowWeeks] = useState(false);
  const [showTopDays, setShowTopDays] = useState(false);
  const [days, setDays] = useState(() => {
    try { return Number(localStorage.getItem("analyticsDays")) || 30; } catch { return 30; }
  });

  useEffect(() => {
    let cancelled = false;
    const qs = new URLSearchParams({ days: String(days) });
    if (company) qs.set("company", company);
    if (track) qs.set("track", track);
    fetch(`${API}?${qs}`)
      .then((r) => { if (!r.ok) throw new Error(`HTTP ${r.status}`); return r.json(); })
      .then((d) => { if (!cancelled) { setData(d); setError(""); } })
      .catch((e) => { if (!cancelled) setError(`Could not load analytics (${e.message}). Is the API running, and was it rebuilt?`); });
    try { localStorage.setItem("analyticsDays", String(days)); } catch { /* ignore */ }
    return () => { cancelled = true; };
  }, [company, days, track]);

  if (error) return <div style={{ ...S.page, color: "#c62828" }}>{error}</div>;
  if (!data) return <div style={S.page}><span style={S.meta}>Loading analytics…</span></div>;

  const sm = data.summary, tm = data.time;
  const windowLabel = days > 0 ? `last ${days} days` : "all time";

  return (
    <div style={S.page}>
      <div style={S.bar}>
        <h2 style={{ margin: 0 }}>Analytics</h2>
        <span style={S.meta}>track: {track || "all"} · days are {data.timezone}</span>
        <label style={S.meta}>Company{" "}
          <select value={company} onChange={(e) => setCompany(e.target.value)} style={{ maxWidth: 280 }}>
            <option value="">All companies ({data.companies.length})</option>
            {data.companies.map((c) => (
              <option key={c.company} value={c.company}>{c.company} — {c.count}</option>
            ))}
          </select>
        </label>
        <label style={S.meta}>Period{" "}
          <select value={days} onChange={(e) => setDays(Number(e.target.value))}>
            <option value={7}>Last 7 days</option>
            <option value={30}>Last 30 days</option>
            <option value={90}>Last 90 days</option>
            <option value={0}>All time</option>
          </select>
        </label>
        {company && <button onClick={() => setCompany("")} style={{ padding: "4px 10px" }}>Clear company</button>}
      </div>

      <div style={S.cards}>
        <Stat value={sm.today} label="Applied today" />
        <Stat value={sm.last7} label="Last 7 days" />
        <Stat value={sm.last30} label="Last 30 days" />
        <Stat value={sm.total} label="All time" />
        <Stat value={sm.avg_per_active_day} label="Avg per active day" />
        <Stat value={sm.best_day ? `${sm.best_day.count}` : "—"}
              label={sm.best_day ? `Best day (${(sm.top_days?.[0]?.weekday ?? WEEKDAYS[parseDay(sm.best_day.date).dow])} ${sm.best_day.date})` : "Best day"}
              title="weekend applications count on Friday. Click to see the top 10 days"
              onClick={() => setShowTopDays(true)} />
        <Stat value={`${sm.streak} weekday${sm.streak === 1 ? "" : "s"}`} label="Current streak" title={STREAK_TIP} />
        <Stat value={sm.longest_streak ? `${sm.longest_streak.days} weekday${sm.longest_streak.days === 1 ? "" : "s"}` : "0 weekdays"}
              label={sm.longest_streak ? `Longest streak (${streakRange(sm.longest_streak)})` : "Longest streak"} title={STREAK_TIP} />
        {data.weekly && (
          <>
            <Stat value={data.weekly.current.count}
                  label={`This week (${data.weekly.current.label.split(" ")[0]})`}
                  title="Click to see every week" onClick={() => setShowWeeks(true)} />
            <Stat value={data.weekly.avg_per_week} label="Avg per week"
                  title="completed weeks, incl. zero weeks" />
          </>
        )}
        <Stat value={sm.distinct_companies} label={`Companies (${windowLabel})`} />
        <Stat value={sm.in_window ? `${((sm.in_window * 5) / 60).toFixed(1)} h` : "—"} label="Total time applying (5 min each)" />
      </div>

      {showWeeks && data.weekly && <WeeklyDrilldown weekly={data.weekly} onClose={() => setShowWeeks(false)} />}
      {showTopDays && <TopDaysDrilldown days={data.summary.top_days || []} onClose={() => setShowTopDays(false)} />}

      <div style={{ marginBottom: 16 }}><DayChart data={data.per_day} /></div>

      <div style={S.grid}>
        <BarList title={`Top companies (${windowLabel})`} rows={data.top_companies} color="#2e7d32" />
        <BarList title="By weekday" rows={data.by_weekday} color="#7b1fa2" />
        <BarList title="Match score band (count applied)" rows={data.by_score_band.map((b) => ({ name: b.band, count: b.count }))} color="#0288d1" />
        <BarList title="Source" rows={data.by_source} />
        <BarList title="Work type" rows={data.by_work_type} color="#546e7a" />
        <BarList title="Resume version" rows={data.by_resume} color="#78909c" />
        <BarList title="Track" rows={data.by_track} color="#ef6c00" />
      </div>

      <div style={S.panel}>
        <h3 style={S.h3}>
          Applications ({data.applications.length}{sm.in_window > data.applications.length ? ` of ${sm.in_window}` : ""}) — {company || "all companies"}, {windowLabel}
        </h3>
        <div style={{ overflowX: "auto" }}>
          <table style={{ width: "100%", borderCollapse: "collapse" }}>
            <thead>
              <tr>
                <th style={S.th}>Applied</th><th style={S.th}>Company</th><th style={S.th}>Title</th>
                <th style={S.th}>Score</th><th style={S.th}>Source</th><th style={S.th}>Time</th><th style={S.th}>Outcome</th>
              </tr>
            </thead>
            <tbody>
              {data.applications.map((a) => (
                <tr key={a.kanban_id}>
                  <td style={{ ...S.td, whiteSpace: "nowrap" }}>{a.applied_at}</td>
                  <td style={S.td}>{a.company}</td>
                  <td style={S.td}>{a.url ? <a href={a.url} target="_blank" rel="noreferrer">{a.title}</a> : a.title}</td>
                  <td style={S.td}>{a.score != null ? Math.round(a.score) : "—"}</td>
                  <td style={S.td}>{a.source || "—"}</td>
                  <td style={S.td}>{a.seconds ? fmtDur(a.seconds) : "—"}</td>
                  <td style={S.td}>{a.outcome}</td>
                </tr>
              ))}
              {data.applications.length === 0 && (
                <tr><td style={S.td} colSpan={7}><span style={S.meta}>No applications in this period.</span></td></tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
