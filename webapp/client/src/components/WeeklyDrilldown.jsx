// Modal listing every ISO week with its application count and a bar for scale.
// Sortable client-side by week (default newest first) or by application count.
import { useState } from "react";
const th = { padding: "6px 8px", borderBottom: "2px solid #ccc", background: "#f6f7f9", textAlign: "left" };
const td = { padding: "5px 8px", borderBottom: "1px solid #eee", whiteSpace: "nowrap" };

const sortBtn = { cursor: "pointer", userSelect: "none" };
const byWeek = (a, b) => (a.week_start < b.week_start ? -1 : a.week_start > b.week_start ? 1 : 0);

export default function WeeklyDrilldown({ weekly, onClose }) {
  const [sort, setSort] = useState({ key: "week", dir: "desc" });
  const max = Math.max(1, ...weekly.weeks.map((w) => w.count));
  const currentStart = weekly.current?.week_start;
  const rows = [...weekly.weeks].sort((a, b) => {
    if (sort.key === "week") return sort.dir === "desc" ? byWeek(b, a) : byWeek(a, b);
    const d = sort.dir === "desc" ? b.count - a.count : a.count - b.count;
    return d !== 0 ? d : byWeek(b, a); // ties: newest week first
  });
  const toggle = (key) =>
    setSort((s) => (s.key === key ? { key, dir: s.dir === "desc" ? "asc" : "desc" } : { key, dir: "desc" }));
  const arrow = (key) => (sort.key === key ? (sort.dir === "desc" ? " ▼" : " ▲") : "");
  const aria = (key) => (sort.key === key ? (sort.dir === "desc" ? "descending" : "ascending") : "none");
  return (
    <div onClick={onClose} role="dialog" aria-modal="true" aria-label="Applications per week"
         style={{ position: "fixed", inset: 0, background: "rgba(0,0,0,.4)", display: "flex", alignItems: "center", justifyContent: "center", zIndex: 1000 }}>
      <div onClick={(e) => e.stopPropagation()}
           style={{ background: "#fff", borderRadius: 8, padding: 16, width: "min(560px, 92vw)", maxHeight: "80vh", display: "flex", flexDirection: "column", boxShadow: "0 8px 30px rgba(0,0,0,.3)" }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
          <h3 style={{ margin: 0, fontSize: 16 }}>Applications per week (ISO, Mon–Sun)</h3>
          <button onClick={onClose} style={{ padding: "4px 10px" }}>Close</button>
        </div>
        <div style={{ overflowY: "auto" }}>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
            <thead>
              <tr>
                <th style={{ ...th, ...sortBtn }} onClick={() => toggle("week")} aria-sort={aria("week")} title="Sort by week">Week{arrow("week")}</th>
                <th style={th}>Monday</th>
                <th style={{ ...th, ...sortBtn, textAlign: "right" }} onClick={() => toggle("apps")} aria-sort={aria("apps")} title="Sort by applications">Apps{arrow("apps")}</th>
                <th style={{ ...th, width: "35%" }} />
              </tr>
            </thead>
            <tbody>
              {rows.map((w) => (
                <tr key={w.week_start} style={w.week_start === currentStart ? { background: "#eef4ff" } : undefined}>
                  <td style={td}>{w.label}{w.week_start === currentStart && <span style={{ color: "#1a73e8", fontSize: 11 }}> (this week)</span>}</td>
                  <td style={td}>{w.week_start}</td>
                  <td style={{ ...td, textAlign: "right" }}><b>{w.count}</b></td>
                  <td style={td}>
                    <div style={{ background: "#f0f2f5", borderRadius: 4, height: 12 }}>
                      <div style={{ width: `${(w.count / max) * 100}%`, background: "#1a73e8", height: 12, borderRadius: 4 }} />
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
