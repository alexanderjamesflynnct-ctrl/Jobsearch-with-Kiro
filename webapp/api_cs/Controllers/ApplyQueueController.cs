using System.Diagnostics;
using System.Text;
using Microsoft.AspNetCore.Mvc;
using Microsoft.Data.Sqlite;
using Microsoft.Extensions.Configuration;
using JobSearchAPI.Data;

namespace JobSearchAPI.Controllers;

/// <summary>
/// The Apply Queue: best-scored, not-yet-applied openings (Searched/Found) in score order,
/// one-click Applied / Skip, and buttons that run the discovery scripts from SearchCode.
/// </summary>
[ApiController]
[Tags("Apply Queue")]
[Route("api/apply-queue")]
public class ApplyQueueController : ControllerBase
{
    private readonly JobSearchDatabase _db;
    private readonly IConfiguration _config;

    // State of the most recent script run (one at a time).
    private static readonly object Gate = new();
    private static bool _running;
    private static string _task = "";
    private static DateTime? _started;
    private static DateTime? _finished;
    private static int? _exitCode;
    private static readonly StringBuilder Output = new();

    // Shared WHERE clauses for the queue list and its total. Work type: remote = flagged remote or
    // "remote" in the location text; onsite = everything else (hybrid and on-site).
    private const string RemoteSql = "(lower(coalesce(j.is_remote, '')) = 'remote' OR lower(coalesce(j.location, '')) LIKE '%remote%')";
    // Each filter as its own clause so the queue can also report how many cards each one hides.
    private const string ScoreSql = "(k.match_score IS NOT NULL AND k.match_score >= @min)";
    private const string AgeSql = @"(@age IS NULL OR (j.date_posted IS NOT NULL AND j.date_posted <> ''
                   AND date(substr(j.date_posted, 1, 10)) >= date('now', '-' || @age || ' days')))";
    private const string WorkSql = "(@work IS NULL OR (@work = 'remote' AND " + RemoteSql + ") OR (@work = 'onsite' AND NOT " + RemoteSql + "))";
    private const string PaySql = @"((j.salary_max IS NULL AND @nopay = 1)
                   OR (j.salary_max IS NOT NULL
                       AND (@pmin IS NULL OR j.salary_max >= @pmin)
                       AND (@pmax IS NULL OR j.salary_min <= @pmax)))";
    private const string FilterSql = @"
              k.status = 'Searched/Found'
              AND (@track IS NULL OR k.track = @track)
              AND " + ScoreSql + @"
              AND " + AgeSql + @"
              AND " + WorkSql + @"
              AND " + PaySql;

    // Source filter: sources to HIDE (e.g. "workday"), as separate parameters @xs0..@xsN.
    private static string SourceClause(int n) => n == 0
        ? "1=1"
        : "lower(coalesce(j.source, '')) NOT IN (" + string.Join(",", Enumerable.Range(0, n).Select(i => "@xs" + i)) + ")";
    private static string Filter(int n) => FilterSql + " AND " + SourceClause(n) + " AND (@co IS NULL OR instr(lower(coalesce(j.company, '')), @co) > 0)";

    private static List<string> ParseSources(string? csv) =>
        (csv ?? "").Split(',', StringSplitOptions.RemoveEmptyEntries | StringSplitOptions.TrimEntries)
                   .Select(x => x.ToLowerInvariant()).Distinct().Take(30).ToList();

    private static bool _payColumnsChecked;

    // Older databases do not have the numeric pay columns yet; add them once (additive, safe).
    private static async Task EnsurePayColumnsAsync(SqliteConnection conn)
    {
        if (_payColumnsChecked) return;
        var have = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        using (var info = conn.CreateCommand())
        {
            info.CommandText = "PRAGMA table_info(job_listings)";
            using var r = await info.ExecuteReaderAsync();
            while (await r.ReadAsync()) have.Add(r.GetString(1));
        }
        foreach (var col in new[] { "salary_min", "salary_max" })
        {
            if (have.Contains(col)) continue;
            using var alter = conn.CreateCommand();
            alter.CommandText = $"ALTER TABLE job_listings ADD COLUMN {col} INTEGER";
            await alter.ExecuteNonQueryAsync();
        }
        _payColumnsChecked = true;
    }

    private static void AddFilterParams(SqliteCommand cmd, string? track, int minScore, string? workType, int? payMin, int? payMax, bool includeNoPay, int? maxAgeDays, List<string>? excludeSources = null, string? company = null)
    {
        var work = (workType ?? "").Trim().ToLowerInvariant();
        cmd.Parameters.AddWithValue("@min", minScore);
        cmd.Parameters.AddWithValue("@track", string.IsNullOrWhiteSpace(track) ? DBNull.Value : track);
        cmd.Parameters.AddWithValue("@work", work == "remote" || work == "onsite" ? work : DBNull.Value);
        cmd.Parameters.AddWithValue("@nopay", includeNoPay ? 1 : 0);
        cmd.Parameters.AddWithValue("@age", maxAgeDays.HasValue && maxAgeDays.Value > 0 ? maxAgeDays.Value : DBNull.Value);
        cmd.Parameters.AddWithValue("@pmin", payMin.HasValue ? payMin.Value : DBNull.Value);
        cmd.Parameters.AddWithValue("@pmax", payMax.HasValue ? payMax.Value : DBNull.Value);
        var co = (company ?? "").Trim().ToLowerInvariant();
        cmd.Parameters.AddWithValue("@co", co.Length == 0 ? DBNull.Value : co);
        var xs = excludeSources ?? new List<string>();
        for (int i = 0; i < xs.Count; i++) cmd.Parameters.AddWithValue("@xs" + i, xs[i]);
    }

    public ApplyQueueController(JobSearchDatabase db, IConfiguration config)
    {
        _db = db;
        _config = config;
    }

    /// <summary>
    /// Openings waiting to be applied to, best score first.
    /// </summary>
    [HttpGet]
    public async Task<IActionResult> GetQueue(
        [FromQuery] string? track = null, [FromQuery] int minScore = 0, [FromQuery] int limit = 100, [FromQuery] int offset = 0,
        [FromQuery] string? workType = null, [FromQuery] int? payMin = null, [FromQuery] int? payMax = null, [FromQuery] bool includeNoPay = true, [FromQuery] int? maxAgeDays = null,
        [FromQuery] string? excludeSources = null, [FromQuery] string? company = null)
    {
        var xs = ParseSources(excludeSources);
        limit = Math.Clamp(limit, 1, 500);
        offset = Math.Max(offset, 0);

        using var conn = _db.CreateConnection();
        await conn.OpenAsync();
        await EnsurePayColumnsAsync(conn);

        using var cmd = conn.CreateCommand();
        cmd.CommandText = @"
            SELECT k.id AS kanban_id, k.match_score, k.resume_version, k.track,
                   j.id AS job_id, j.title, j.company, j.location, j.url, j.salary,
                   j.salary_min, j.salary_max,
                   CASE WHEN " + RemoteSql + @" THEN 'Remote'
                        WHEN lower(coalesce(j.is_remote, '')) = 'hybrid' THEN 'Hybrid'
                        WHEN lower(coalesce(j.is_remote, '')) = 'on-site' THEN 'On-site'
                        ELSE '' END AS work_type,
                   j.source, j.date_posted, j.is_remote
            FROM kanban_jobs k
            JOIN job_listings j ON j.id = k.job_listing_id
            WHERE " + Filter(xs.Count) + @"
            ORDER BY k.match_score DESC, j.date_posted DESC
            LIMIT @limit OFFSET @offset";
        AddFilterParams(cmd, track, minScore, workType, payMin, payMax, includeNoPay, maxAgeDays, xs, company);
        cmd.Parameters.AddWithValue("@limit", limit);
        cmd.Parameters.AddWithValue("@offset", offset);

        var items = new List<Dictionary<string, object?>>();
        using (var reader = await cmd.ExecuteReaderAsync())
        {
            while (await reader.ReadAsync())
            {
                var row = new Dictionary<string, object?>();
                for (int i = 0; i < reader.FieldCount; i++)
                    row[reader.GetName(i)] = reader.IsDBNull(i) ? null : reader.GetValue(i);
                items.Add(row);
            }
        }

        using var totalCmd = conn.CreateCommand();
        totalCmd.CommandText = @"
            SELECT COUNT(*)
            FROM kanban_jobs k
            JOIN job_listings j ON j.id = k.job_listing_id
            WHERE " + Filter(xs.Count);
        AddFilterParams(totalCmd, track, minScore, workType, payMin, payMax, includeNoPay, maxAgeDays, xs, company);
        var total = Convert.ToInt32(await totalCmd.ExecuteScalarAsync());

        using var clearCmd = conn.CreateCommand();
        clearCmd.CommandText = @"
            SELECT COUNT(*)
            FROM kanban_jobs k
            WHERE k.status = 'Searched/Found'
              AND (@track IS NULL OR k.track = @track)
              AND NOT EXISTS (SELECT 1 FROM kanban_history h WHERE h.kanban_id = k.id)
              AND NOT EXISTS (SELECT 1 FROM kanban_notes n WHERE n.kanban_id = k.id)";
        clearCmd.Parameters.AddWithValue("@track", string.IsNullOrWhiteSpace(track) ? DBNull.Value : track);
        var clearable = Convert.ToInt32(await clearCmd.ExecuteScalarAsync());

        // How many Searched/Found cards each filter hides on its own (a card can fail several filters).
        using var hideCmd = conn.CreateCommand();
        hideCmd.CommandText = @"
            SELECT COUNT(*),
                   SUM(CASE WHEN NOT " + ScoreSql + @" THEN 1 ELSE 0 END),
                   SUM(CASE WHEN NOT " + WorkSql + @" THEN 1 ELSE 0 END),
                   SUM(CASE WHEN NOT " + AgeSql + @" THEN 1 ELSE 0 END),
                   SUM(CASE WHEN j.salary_max IS NOT NULL AND NOT " + PaySql + @" THEN 1 ELSE 0 END),
                   SUM(CASE WHEN j.salary_max IS NULL AND NOT " + PaySql + @" THEN 1 ELSE 0 END),
                   SUM(CASE WHEN NOT " + SourceClause(xs.Count) + @" THEN 1 ELSE 0 END)
            FROM kanban_jobs k
            JOIN job_listings j ON j.id = k.job_listing_id
            WHERE k.status = 'Searched/Found' AND (@track IS NULL OR k.track = @track)";
        AddFilterParams(hideCmd, track, minScore, workType, payMin, payMax, includeNoPay, maxAgeDays, xs);
        object filteredOut;
        using (var hr = await hideCmd.ExecuteReaderAsync())
        {
            await hr.ReadAsync();
            long N(int i) => hr.IsDBNull(i) ? 0 : Convert.ToInt64(hr.GetValue(i));
            filteredOut = new { all_cards = N(0), score = N(1), work_type = N(2), age = N(3), pay_range = N(4), no_pay = N(5), source = N(6) };
        }

        // "Today" is the user's local day (settings.timezone, default America/New_York), the same rule the
        // Dashboard uses, not the UTC day.
        using var tzCmd = conn.CreateCommand();
        tzCmd.CommandText = "SELECT value FROM settings WHERE key = 'timezone'";
        var tzId = (await tzCmd.ExecuteScalarAsync())?.ToString() ?? "America/New_York";
        string dayStart, dayEnd;
        try
        {
            var tz = TimeZoneInfo.FindSystemTimeZoneById(tzId);
            var startLocal = TimeZoneInfo.ConvertTimeFromUtc(DateTime.UtcNow, tz).Date;
            dayStart = TimeZoneInfo.ConvertTimeToUtc(startLocal, tz).ToString("yyyy-MM-ddTHH:mm:ssZ");
            dayEnd = TimeZoneInfo.ConvertTimeToUtc(startLocal.AddDays(1), tz).ToString("yyyy-MM-ddTHH:mm:ssZ");
        }
        catch
        {
            var d = DateTime.UtcNow.ToString("yyyy-MM-dd");
            dayStart = d + "T00:00:00Z";
            dayEnd = d + "T23:59:59Z";
        }
        using var today = conn.CreateCommand();
        today.CommandText = "SELECT COUNT(DISTINCT kanban_id) FROM kanban_history WHERE to_status = 'Applied' AND changed_at >= @s AND changed_at < @e";
        today.Parameters.AddWithValue("@s", dayStart);
        today.Parameters.AddWithValue("@e", dayEnd);
        var appliedToday = Convert.ToInt32(await today.ExecuteScalarAsync());

        return Ok(new { items, total, clearable, applied_today = appliedToday, filtered_out = filteredOut });
    }

    /// <summary>
    /// Sources present among Searched/Found cards, with counts (feeds the Source filter).
    /// </summary>
    [HttpGet("sources")]
    public async Task<IActionResult> GetSources([FromQuery] string? track = null)
    {
        using var conn = _db.CreateConnection();
        await conn.OpenAsync();
        using var cmd = conn.CreateCommand();
        cmd.CommandText = @"
            SELECT lower(coalesce(j.source, '')) AS source, COUNT(*) AS n
            FROM kanban_jobs k
            JOIN job_listings j ON j.id = k.job_listing_id
            WHERE k.status = 'Searched/Found' AND (@track IS NULL OR k.track = @track)
            GROUP BY 1
            ORDER BY n DESC";
        cmd.Parameters.AddWithValue("@track", string.IsNullOrWhiteSpace(track) ? DBNull.Value : track);
        var list = new List<object>();
        using var r = await cmd.ExecuteReaderAsync();
        while (await r.ReadAsync()) list.Add(new { source = r.GetString(0), count = r.GetInt32(1) });
        return Ok(list);
    }

    /// <summary>
    /// Marks a queued opening as Applied (moves the Kanban card, logs history).
    /// </summary>
    [HttpPost("{id:int}/applied")]
    public async Task<IActionResult> MarkApplied(int id)
    {
        using var conn = _db.CreateConnection();
        await conn.OpenAsync();
        return await MoveAsync(conn, id, "Applied", null) ? Ok(new { message = "Applied" }) : NotFound();
    }

    /// <summary>
    /// Skips a queued opening: moves it to the Skipped status (not Failed, not counted as applied).
    /// Refused with 409 for any card that was applied to or is in progress.
    /// </summary>
    [HttpPost("{id:int}/skip")]
    public async Task<IActionResult> Skip(int id)
    {
        using var conn = _db.CreateConnection();
        await conn.OpenAsync();
        if (await SkippedGuard.BlocksAsync(conn, id))
            return Conflict(new { error = "This card was applied to (or is in progress), so it cannot be Skipped." });
        return await MoveAsync(conn, id, "Skipped", null) ? Ok(new { message = "Skipped" }) : NotFound();
    }

    /// <summary>
    /// End-of-day cleanup: deletes every opening in this track that is still sitting untouched in
    /// Searched/Found (never moved, no notes). Applied, Skipped and in-progress cards are never touched.
    /// Tomorrow's pull re-adds anything that is still posted.
    /// </summary>
    [HttpDelete("clear")]
    public async Task<IActionResult> ClearRest([FromQuery] string? track = null)
    {
        using var conn = _db.CreateConnection();
        await conn.OpenAsync();
        using var tx = conn.BeginTransaction();

        var targets = new List<(int kanbanId, string jobId)>();
        using (var find = conn.CreateCommand())
        {
            find.Transaction = tx;
            find.CommandText = @"
                SELECT k.id, k.job_listing_id
                FROM kanban_jobs k
                WHERE k.status = 'Searched/Found'
              AND (@track IS NULL OR k.track = @track)
              AND NOT EXISTS (SELECT 1 FROM kanban_history h WHERE h.kanban_id = k.id)
              AND NOT EXISTS (SELECT 1 FROM kanban_notes n WHERE n.kanban_id = k.id)";
            find.Parameters.AddWithValue("@track", string.IsNullOrWhiteSpace(track) ? DBNull.Value : track);
            using var reader = await find.ExecuteReaderAsync();
            while (await reader.ReadAsync()) targets.Add((reader.GetInt32(0), reader.GetString(1)));
        }

        foreach (var (kanbanId, jobId) in targets)
        {
            // Detach CRM rows first (same as the existing stale-job delete) so no FOREIGN KEY error.
            await ExecAsync(conn, tx, "UPDATE contacts SET job_listing_id = NULL WHERE job_listing_id = @jid", null, jobId);
            await ExecAsync(conn, tx, "UPDATE outreach SET job_listing_id = NULL WHERE job_listing_id = @jid", null, jobId);
            await ExecAsync(conn, tx, "UPDATE email_messages SET matched_job_id = NULL WHERE matched_job_id = @jid", null, jobId);
            await ExecAsync(conn, tx, "UPDATE interview_log SET kanban_id = NULL WHERE kanban_id = @kid", kanbanId, null);
            await ExecAsync(conn, tx, "DELETE FROM job_timers WHERE kanban_id = @kid", kanbanId, null);
            await ExecAsync(conn, tx, "DELETE FROM kanban_jobs WHERE id = @kid", kanbanId, null);
            await ExecAsync(conn, tx, "DELETE FROM job_listings WHERE id = @jid", null, jobId);
        }

        tx.Commit();
        return Ok(new { message = $"Cleared {targets.Count} untouched opening(s)", deleted = targets.Count });
    }

    private static async Task ExecAsync(SqliteConnection conn, SqliteTransaction tx, string sql, int? kanbanId, string? jobId)
    {
        using var cmd = conn.CreateCommand();
        cmd.Transaction = tx;
        cmd.CommandText = sql;
        if (kanbanId.HasValue) cmd.Parameters.AddWithValue("@kid", kanbanId.Value);
        if (jobId != null) cmd.Parameters.AddWithValue("@jid", jobId);
        await cmd.ExecuteNonQueryAsync();
    }

    private static async Task<bool> MoveAsync(SqliteConnection conn, int id, string status, string? failType)
    {
        var at = DateTime.UtcNow.ToString("yyyy-MM-ddTHH:mm:ssZ");

        using var get = conn.CreateCommand();
        get.CommandText = "SELECT status FROM kanban_jobs WHERE id = @id";
        get.Parameters.AddWithValue("@id", id);
        var from = (await get.ExecuteScalarAsync())?.ToString();
        if (from == null) return false;

        using var upd = conn.CreateCommand();
        upd.CommandText = failType == null
            ? "UPDATE kanban_jobs SET status = @s, is_active = 0, updated_at = @at WHERE id = @id"
            : "UPDATE kanban_jobs SET status = @s, fail_type = @ft, is_active = 0, updated_at = @at WHERE id = @id";
        upd.Parameters.AddWithValue("@s", status);
        if (failType != null) upd.Parameters.AddWithValue("@ft", failType);
        upd.Parameters.AddWithValue("@at", at);
        upd.Parameters.AddWithValue("@id", id);
        await upd.ExecuteNonQueryAsync();

        using var hist = conn.CreateCommand();
        hist.CommandText = "INSERT INTO kanban_history (kanban_id, from_status, to_status, changed_at) VALUES (@kid, @from, @to, @at)";
        hist.Parameters.AddWithValue("@kid", id);
        hist.Parameters.AddWithValue("@from", from);
        hist.Parameters.AddWithValue("@to", status);
        hist.Parameters.AddWithValue("@at", at);
        await hist.ExecuteNonQueryAsync();
        return true;
    }

    /// <summary>
    /// Starts one of the discovery scripts in SearchCode: task = "discovery" (employer job boards)
    /// or "email" (job-alert emails; optional days 1-14). Only these two fixed scripts can run.
    /// </summary>
    [HttpPost("run")]
    public async Task<IActionResult> Run([FromBody] Dictionary<string, string> body)
    {
        var task = body?.GetValueOrDefault("task")?.Trim() ?? "";
        string script;
        var extra = new List<string>();
        if (task == "discovery")
        {
            script = "ats_discovery.py";
        }
        else if (task == "email")
        {
            script = "email_alert_ingest.py";
            var days = 3;
            if (body != null && body.TryGetValue("days", out var d) && int.TryParse(d, out var parsed)) days = Math.Clamp(parsed, 1, 14);
            extra.Add("--days");
            extra.Add(days.ToString());
        }
        else
        {
            return BadRequest(new { error = "task must be 'discovery' or 'email'" });
        }

        string workDir;
        using (var conn = _db.CreateConnection())
        {
            await conn.OpenAsync();
            workDir = Path.GetDirectoryName(conn.DataSource) ?? ".";
        }
        if (!System.IO.File.Exists(Path.Combine(workDir, script)))
            return NotFound(new { error = $"{script} not found in {workDir}" });

        lock (Gate)
        {
            if (_running) return Conflict(new { error = "A run is already in progress", task = _task });
            _running = true;
            _task = task;
            _started = DateTime.UtcNow;
            _finished = null;
            _exitCode = null;
            Output.Clear();
        }

        try
        {
            var psi = new ProcessStartInfo
            {
                FileName = _config["Python:Executable"] ?? "python",
                WorkingDirectory = workDir,
                RedirectStandardOutput = true,
                RedirectStandardError = true,
                UseShellExecute = false,
                CreateNoWindow = true,
                StandardOutputEncoding = Encoding.UTF8,
                StandardErrorEncoding = Encoding.UTF8,
            };
            psi.Environment["PYTHONIOENCODING"] = "utf-8";
            psi.ArgumentList.Add(script);
            psi.ArgumentList.Add("--execute");
            foreach (var a in extra) psi.ArgumentList.Add(a);

            var proc = new Process { StartInfo = psi, EnableRaisingEvents = true };
            proc.OutputDataReceived += (_, e) => { if (e.Data != null) lock (Gate) Output.AppendLine(e.Data); };
            proc.ErrorDataReceived += (_, e) => { if (e.Data != null) lock (Gate) Output.AppendLine(e.Data); };
            proc.Exited += (_, _) =>
            {
                lock (Gate)
                {
                    _exitCode = proc.ExitCode;
                    _finished = DateTime.UtcNow;
                    _running = false;
                }
            };
            proc.Start();
            proc.BeginOutputReadLine();
            proc.BeginErrorReadLine();
        }
        catch (Exception ex)
        {
            lock (Gate)
            {
                Output.AppendLine("Could not start python: " + ex.Message);
                _exitCode = -1;
                _finished = DateTime.UtcNow;
                _running = false;
            }
            return StatusCode(500, new { error = "Could not start python: " + ex.Message + ". Set Python:Executable in appsettings.json if python is not on PATH." });
        }

        return Ok(new { message = "Started", task });
    }

    /// <summary>
    /// Progress and output of the most recent script run.
    /// </summary>
    [HttpGet("run/status")]
    public IActionResult RunStatus()
    {
        lock (Gate)
        {
            var text = Output.ToString();
            if (text.Length > 6000) text = text.Substring(text.Length - 6000);
            return Ok(new { running = _running, task = _task, started = _started, finished = _finished, exit_code = _exitCode, output = text });
        }
    }
}
