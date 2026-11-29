using JobSearchAPI.Data;
using Microsoft.Data.Sqlite;

namespace JobSearchAPI.Maintenance;

/// <summary>Thrown when maintenance finishes but the database must stay offline for a human to inspect.</summary>
public sealed class KeepDownException : Exception
{
    public KeepDownException(string message) : base(message) { }
}

/// <summary>
/// Nightly job (default 02:00 local): raise the "DB Down for maintenance" flag, take a verified
/// backup, and ONLY THEN run maintenance. The flag is lowered when everything finishes.
/// Also used by the manual "Backup now" button.
/// </summary>
public sealed class DbMaintenanceService : BackgroundService
{
    private readonly DbMaintenanceState _state;
    private readonly MaintenanceLog _log;
    private readonly JobSearchDatabase _db;
    private readonly IConfiguration _config;
    private readonly ILogger<DbMaintenanceService> _logger;
    private readonly SemaphoreSlim _gate = new(1, 1);

    public DbMaintenanceService(DbMaintenanceState state, MaintenanceLog log, JobSearchDatabase db,
        IConfiguration config, ILogger<DbMaintenanceService> logger)
    {
        _state = state; _log = log; _db = db; _config = config; _logger = logger;
    }

    public bool IsRunning => _gate.CurrentCount == 0;
    public DateTime NextScheduledRun { get; private set; }

    private string BackupDir
    {
        get
        {
            var configured = _config["Maintenance:BackupDir"];
            return string.IsNullOrWhiteSpace(configured)
                ? Path.Combine(_state.DataDir, "db_backups")
                : Path.GetFullPath(configured);
        }
    }

    private int Retention => int.TryParse(_config["Maintenance:BackupRetention"], out var n) && n > 0 ? n : 14;

    // ── Scheduling ───────────────────────────────────────────────────────────

    protected override async Task ExecuteAsync(CancellationToken stoppingToken)
    {
        NextScheduledRun = NextRun(DateTime.Now);
        try
        {
            // If the PC was off at 02:00 the nightly run is missed; catch up shortly after startup.
            var catchUp = !string.Equals(_config["Maintenance:CatchUpOnStartup"], "false", StringComparison.OrdinalIgnoreCase);
            var last = _log.LastSuccess("backup");
            var stale = last is null || DateTimeOffset.Parse(last.StartedAt) < DateTimeOffset.UtcNow.AddHours(-26);
            if (catchUp && stale)
            {
                _logger.LogInformation("No successful backup in the last 26h; catch-up run in 2 minutes.");
                await Task.Delay(TimeSpan.FromMinutes(2), stoppingToken);
                await SafeRunNightlyAsync("catch-up", stoppingToken);
            }

            while (!stoppingToken.IsCancellationRequested)
            {
                NextScheduledRun = NextRun(DateTime.Now);
                var delay = NextScheduledRun - DateTime.Now;
                if (delay > TimeSpan.Zero) await Task.Delay(delay, stoppingToken);
                await SafeRunNightlyAsync("scheduled", stoppingToken);
                await Task.Delay(TimeSpan.FromSeconds(5), stoppingToken); // avoid double-firing in the same second
            }
        }
        catch (OperationCanceledException) { /* shutting down */ }
    }

    private async Task SafeRunNightlyAsync(string trigger, CancellationToken ct)
    {
        try { await RunNightlyAsync(trigger, ct); }
        catch (OperationCanceledException) { throw; }
        catch (Exception ex) { _logger.LogError(ex, "Nightly maintenance ({Trigger}) failed", trigger); }
    }

    private DateTime NextRun(DateTime now)
    {
        var at = TimeSpan.TryParse(_config["Maintenance:RunAtLocalTime"], out var t) ? t : new TimeSpan(2, 0, 0);
        var candidate = now.Date + at;
        if (candidate <= now) candidate = candidate.AddDays(1);
        if (TimeZoneInfo.Local.IsInvalidTime(candidate)) candidate = candidate.AddHours(1); // DST gap
        return candidate;
    }

    // ── Entry points ─────────────────────────────────────────────────────────

    /// <summary>Flag down → backup → (only if backup succeeded) maintenance → flag up.</summary>
    public async Task RunNightlyAsync(string trigger, CancellationToken ct)
    {
        if (!await _gate.WaitAsync(0, ct))
            throw new InvalidOperationException("A backup or maintenance task is already running.");
        var keepDown = false;
        try
        {
            _state.SetDown("nightly", "Nightly backup and database maintenance in progress", "scheduler");
            await DrainAsync(ct);

            var backup = await BackupCoreAsync(trigger, ct);
            if (backup.Status != "success")
            {
                // Never run maintenance without a good backup. DB itself is untouched, so bring it back up.
                _logger.LogError("Backup failed; maintenance skipped: {Message}", backup.Message);
                return;
            }

            try { await MaintenanceCoreAsync(trigger, ct); }
            catch (KeepDownException ex)
            {
                keepDown = true;
                _state.SetDown("integrity-failure",
                    ex.Message + " Restore the newest file in db_backups, then clear this flag.",
                    "scheduler", sticky: true);
            }
            catch (Exception ex) { _logger.LogError(ex, "Maintenance failed (already logged)"); }
        }
        finally
        {
            if (!keepDown) _state.Clear();
            _gate.Release();
        }
    }

    /// <summary>Manual "Backup now" button. Same flag handling as the nightly run, backup only.</summary>
    public async Task<MaintenanceEntry> RunManualBackupAsync(CancellationToken ct)
    {
        if (!await _gate.WaitAsync(0, ct))
            throw new InvalidOperationException("A backup or maintenance task is already running.");
        try
        {
            _state.SetDown("backup", "Manual backup in progress", "manual");
            await DrainAsync(ct);
            return await BackupCoreAsync("manual", ct);
        }
        finally
        {
            _state.Clear();
            _gate.Release();
        }
    }

    // ── Backup ───────────────────────────────────────────────────────────────

    private async Task<MaintenanceEntry> BackupCoreAsync(string trigger, CancellationToken ct)
    {
        var entry = _log.Start("backup", trigger);
        string? dest = null;
        try
        {
            Directory.CreateDirectory(BackupDir);
            dest = Path.Combine(BackupDir, $"jobs_{DateTime.Now:yyyyMMdd_HHmmss}.db");
            var target = dest;
            await Task.Run(() =>
            {
                using var src = new SqliteConnection($"Data Source={_db.DbPath};Mode=ReadOnly;Pooling=False");
                using var dst = new SqliteConnection($"Data Source={target};Pooling=False");
                src.Open();
                dst.Open();
                src.BackupDatabase(dst);   // SQLite online-backup API: consistent copy
            }, ct);

            var check = await Task.Run(() => IntegrityCheck(target), ct);
            if (check != "ok")
            {
                var bad = target + ".FAILED";
                File.Move(target, bad, overwrite: true);
                throw new InvalidOperationException($"Backup failed its integrity check ({check}); kept as {Path.GetFileName(bad)}.");
            }

            var size = new FileInfo(target).Length;
            Prune();
            _log.Finish(entry, "success", $"Backup verified (integrity ok), {size / 1024.0 / 1024.0:F1} MB.",
                Path.GetFileName(target), size);
        }
        catch (Exception ex)
        {
            _log.Finish(entry, "failed", ex.Message);
        }
        return entry;
    }

    private void Prune()
    {
        var files = new DirectoryInfo(BackupDir).GetFiles("jobs_*.db")
            .OrderByDescending(f => f.Name).Skip(Retention);
        foreach (var f in files)
        {
            try { f.Delete(); } catch (Exception ex) { _logger.LogWarning(ex, "Could not prune {File}", f.Name); }
        }
    }

    // ── Maintenance ──────────────────────────────────────────────────────────

    private async Task MaintenanceCoreAsync(string trigger, CancellationToken ct)
    {
        var entry = _log.Start("maintenance", trigger);
        var details = new Dictionary<string, string>();
        try
        {
            var before = new FileInfo(_db.DbPath).Length;
            await Task.Run(() =>
            {
                using var c = new SqliteConnection($"Data Source={_db.DbPath};Pooling=False");
                c.Open();

                var pre = Scalar(c, "PRAGMA integrity_check");
                details["integrityBefore"] = pre;
                if (pre != "ok")
                    throw new InvalidOperationException($"Integrity check failed BEFORE maintenance ({pre}); maintenance skipped, database left untouched.");

                Exec(c, "REINDEX");
                Exec(c, "ANALYZE");
                Exec(c, "PRAGMA optimize");
                Exec(c, "VACUUM");

                details["integrityAfter"] = Scalar(c, "PRAGMA integrity_check");
                details["foreignKeyViolations"] = Count(c, "PRAGMA foreign_key_check").ToString();
                details["nonIsoHistoryTimestamps"] = Count(c,
                    "SELECT 1 FROM kanban_history WHERE changed_at NOT GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]T[0-9][0-9]:[0-9][0-9]:[0-9][0-9]Z'").ToString();
            }, ct);

            var after = new FileInfo(_db.DbPath).Length;
            details["sizeBeforeBytes"] = before.ToString();
            details["sizeAfterBytes"] = after.ToString();

            if (details["integrityAfter"] != "ok")
            {
                _log.Finish(entry, "failed", $"Integrity check FAILED after maintenance ({details["integrityAfter"]}). Database kept offline.", details: details);
                throw new KeepDownException("Integrity check failed after maintenance.");
            }

            _log.Finish(entry, "success",
                $"REINDEX, ANALYZE, OPTIMIZE, VACUUM done; integrity ok. {before / 1024.0 / 1024.0:F1} MB → {after / 1024.0 / 1024.0:F1} MB.",
                sizeBytes: after, details: details);
        }
        catch (KeepDownException) { throw; }
        catch (Exception ex)
        {
            _log.Finish(entry, "failed", ex.Message, details: details);
        }
    }

    // ── Helpers ──────────────────────────────────────────────────────────────

    /// <summary>Give in-flight requests a moment to finish and release SQLite file handles.</summary>
    private static async Task DrainAsync(CancellationToken ct)
    {
        await Task.Delay(TimeSpan.FromSeconds(2), ct);
        SqliteConnection.ClearAllPools();
    }

    private static string IntegrityCheck(string path)
    {
        using var c = new SqliteConnection($"Data Source={path};Mode=ReadOnly;Pooling=False");
        c.Open();
        return Scalar(c, "PRAGMA integrity_check");
    }

    private static string Scalar(SqliteConnection c, string sql)
    {
        using var cmd = c.CreateCommand();
        cmd.CommandText = sql;
        return cmd.ExecuteScalar()?.ToString() ?? "";
    }

    private static void Exec(SqliteConnection c, string sql)
    {
        using var cmd = c.CreateCommand();
        cmd.CommandText = sql;
        cmd.CommandTimeout = 600;
        cmd.ExecuteNonQuery();
    }

    private static int Count(SqliteConnection c, string sql)
    {
        using var cmd = c.CreateCommand();
        cmd.CommandText = sql;
        using var r = cmd.ExecuteReader();
        var n = 0;
        while (r.Read()) n++;
        return n;
    }
}
