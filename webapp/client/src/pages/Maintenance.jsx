import { useCallback, useEffect, useState } from "react";

const API = "http://localhost:5300/api/Maintenance";

const fmtTime = (iso) => (iso ? new Date(iso).toLocaleString() : "—");
const fmtDur = (ms) => {
  if (ms == null) return "—";
  if (ms < 1000) return `${ms} ms`;
  const s = ms / 1000;
  return s < 60 ? `${s.toFixed(1)} s` : `${Math.floor(s / 60)} m ${Math.round(s % 60)} s`;
};
const fmtSize = (b) => (b == null ? "—" : `${(b / 1024 / 1024).toFixed(1)} MB`);

export default function Maintenance() {
  const [status, setStatus] = useState(null);
  const [log, setLog] = useState([]);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState(null);

  const load = useCallback(async () => {
    try {
      const [s, l] = await Promise.all([
        fetch(`${API}/status`).then((r) => r.json()),
        fetch(`${API}/log?limit=200`).then((r) => r.json()),
      ]);
      setStatus(s);
      setLog(Array.isArray(l) ? l : []);
    } catch {
      setMsg({ error: true, text: "Could not reach the API." });
    }
  }, []);

  useEffect(() => {
    load();
    const t = setInterval(load, 5000);
    return () => clearInterval(t);
  }, [load]);

  const runBackup = async () => {
    setBusy(true);
    setMsg(null);
    try {
      const r = await fetch(`${API}/backup`, { method: "POST" });
      const j = await r.json().catch(() => ({}));
      if (r.ok) setMsg({ error: false, text: `Backup complete: ${j.backupFile}` });
      else setMsg({ error: true, text: j.error || j.message || `Backup failed (${r.status})` });
    } catch {
      setMsg({ error: true, text: "Backup request failed." });
    }
    setBusy(false);
    load();
  };

  const clearFlag = async () => {
    if (!window.confirm("Clear the DB-down flag? Only do this after checking or restoring the database.")) return;
    const r = await fetch(`${API}/clear-flag`, { method: "POST" });
    const j = await r.json().catch(() => ({}));
    setMsg(r.ok ? { error: false, text: "Flag cleared." } : { error: true, text: j.error || "Could not clear flag." });
    load();
  };

  return (
    <div className="maintenance-page">
      <h3>Database Maintenance &amp; Backups</h3>

      {status?.dbDown && (
        <div className="error-banner">
          DB Down for maintenance — {status.reason || status.task}
          {status.since ? ` (since ${fmtTime(status.since)})` : ""}
          {status.sticky && (
            <>
              {" "}
              <button className="btn-primary" onClick={clearFlag}>Clear flag</button>
            </>
          )}
        </div>
      )}

      <div style={{ display: "flex", gap: 24, flexWrap: "wrap", alignItems: "center", margin: "12px 0" }}>
        <div><strong>Status:</strong> {status ? (status.dbDown ? "Offline" : "Online") : "…"}</div>
        <div><strong>Next scheduled run:</strong> {status?.nextScheduledRun ? fmtTime(status.nextScheduledRun) : "—"}</div>
        <div><strong>Last backup:</strong> {fmtTime(status?.lastBackup?.finishedAt)}</div>
        <div><strong>Last maintenance:</strong> {fmtTime(status?.lastMaintenance?.finishedAt)}</div>
        <button className="btn-primary" onClick={runBackup} disabled={busy || status?.running}>
          {busy || status?.running ? "Working…" : "Run backup now"}
        </button>
      </div>
      <p style={{ fontSize: 13, opacity: 0.75, margin: "0 0 12px" }}>
        Backups take the database offline for a few seconds. Nightly at 02:00: backup first, then maintenance.
      </p>

      {msg && <div className={msg.error ? "msg error" : "msg"}>{msg.text}</div>}

      <table className="job-table">
        <thead>
          <tr>
            <th>Started</th>
            <th>Type</th>
            <th>Trigger</th>
            <th>Status</th>
            <th>Duration</th>
            <th>Size</th>
            <th>File</th>
            <th>Details</th>
          </tr>
        </thead>
        <tbody>
          {log.length === 0 && (
            <tr><td colSpan={8}>No backups or maintenance runs recorded yet.</td></tr>
          )}
          {log.map((e) => (
            <tr key={e.id}>
              <td>{fmtTime(e.startedAt)}</td>
              <td>{e.type}</td>
              <td>{e.trigger}</td>
              <td className={e.status === "success" ? "status-done" : e.status === "running" ? "" : "status-error"}>
                {e.status}
              </td>
              <td>{fmtDur(e.durationMs)}</td>
              <td>{fmtSize(e.sizeBytes)}</td>
              <td>{e.backupFile || "—"}</td>
              <td>{e.message}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
