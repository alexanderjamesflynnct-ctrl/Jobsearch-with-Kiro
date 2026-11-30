// Modal listing the top 10 report days (weekend applications are counted on Friday) with a bar for scale.
const th = { padding: "6px 8px", borderBottom: "2px solid #ccc", background: "#f6f7f9", textAlign: "left" };
const td = { padding: "5px 8px", borderBottom: "1px solid #eee", whiteSpace: "nowrap" };

export default function TopDaysDrilldown({ days, onClose }) {
  const max = Math.max(1, ...days.map((d) => d.count));
  return (
    <div onClick={onClose} role="dialog" aria-modal="true" aria-label="Top 10 days"
         style={{ position: "fixed", inset: 0, background: "rgba(0,0,0,.4)", display: "flex", alignItems: "center", justifyContent: "center", zIndex: 1000 }}>
      <div onClick={(e) => e.stopPropagation()}
           style={{ background: "#fff", borderRadius: 8, padding: 16, width: "min(560px, 92vw)", maxHeight: "80vh", display: "flex", flexDirection: "column", boxShadow: "0 8px 30px rgba(0,0,0,.3)" }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
          <h3 style={{ margin: 0, fontSize: 16 }}>Top 10 days <span style={{ fontWeight: 400, fontSize: 12, color: "#666" }}>(weekend applications count on Friday)</span></h3>
          <button onClick={onClose} style={{ padding: "4px 10px" }}>Close</button>
        </div>
        <div style={{ overflowY: "auto" }}>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: 13 }}>
            <thead>
              <tr>
                <th style={th}>#</th>
                <th style={th}>Day</th>
                <th style={{ ...th, textAlign: "right" }}>Apps</th>
                <th style={{ ...th, width: "35%" }} />
              </tr>
            </thead>
            <tbody>
              {days.map((d) => (
                <tr key={d.date}>
                  <td style={td}>{d.rank}</td>
                  <td style={td}>
                    {d.weekday} {d.date}
                    {d.weekend_count > 0 && <span style={{ color: "#666", fontSize: 11 }}> (incl. {d.weekend_count} from weekend)</span>}
                  </td>
                  <td style={{ ...td, textAlign: "right" }}><b>{d.count}</b></td>
                  <td style={td}>
                    <div style={{ background: "#f0f2f5", borderRadius: 4, height: 12 }}>
                      <div style={{ width: `${(d.count / max) * 100}%`, background: "#1a73e8", height: 12, borderRadius: 4 }} />
                    </div>
                  </td>
                </tr>
              ))}
              {days.length === 0 && (
                <tr><td style={td} colSpan={4}>No applications yet.</td></tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
