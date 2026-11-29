using Microsoft.AspNetCore.Mvc;
using Microsoft.Data.Sqlite;
using JobSearchAPI.Data;

namespace JobSearchAPI.Controllers;

/// <summary>
/// Review queue for Gmail-ingested emails. The Gmail tracker's auto-classify and
/// auto-match are too crude to drive the kanban directly, so every ingested email
/// is triaged here by a human: dismiss as irrelevant, (re)assign the matching job,
/// then apply the outcome (rejection -> Failed, interview -> Interviewed) with a
/// kanban_history entry. Nothing changes the pipeline without an explicit action.
/// </summary>
[ApiController]
[Route("api/[controller]")]
[Tags("EmailReview")]
public class EmailReviewController : ControllerBase
{
    private readonly JobSearchDatabase _db;

    public EmailReviewController(JobSearchDatabase db)
    {
        _db = db;
    }

    // fail_type strings MUST match the live DB vocabulary exactly.
    private const string FailRejected = "Rejected by Employer";
    private const string FailNoLonger = "No Longer Accepting Applications";

    /// <summary>
    /// Lists emails for review. Defaults to review_status='pending'. Each row carries
    /// the (best-effort) matched job's company/title/status so the operator can judge.
    /// </summary>
    [HttpGet]
    public async Task<IActionResult> GetEmails([FromQuery] string status = "pending")
    {
        using var conn = _db.CreateConnection();
        await conn.OpenAsync();
        using var cmd = conn.CreateCommand();
        cmd.CommandText = @"
            SELECT e.id, e.from_addr, e.from_name, e.subject, e.snippet,
                   e.received_at, e.classification, e.matched_job_id, e.review_status,
                   e.applied_to_kanban,
                   j.company AS matched_company, j.title AS matched_title, j.url AS matched_url,
                   k.status  AS matched_job_status
            FROM email_messages e
            LEFT JOIN job_listings j ON j.id = e.matched_job_id
            LEFT JOIN kanban_jobs  k ON k.job_listing_id = e.matched_job_id
            WHERE e.review_status = @status
            ORDER BY e.received_at DESC";
        cmd.Parameters.AddWithValue("@status", status);

        return Ok(await ReadRows(cmd));
    }

    /// <summary>Full body text of one email (loaded only when its row is expanded).</summary>
    [HttpGet("{id:int}/body")]
    public async Task<IActionResult> GetBody(int id)
    {
        using var conn = _db.CreateConnection();
        await conn.OpenAsync();
        using var cmd = conn.CreateCommand();
        cmd.CommandText = "SELECT body_text FROM email_messages WHERE id = @id";
        cmd.Parameters.AddWithValue("@id", id);
        using var reader = await cmd.ExecuteReaderAsync();
        if (!await reader.ReadAsync()) return NotFound(new { error = "email not found" });
        return Ok(new { id, body_text = reader.IsDBNull(0) ? "" : reader.GetString(0) });
    }

    /// <summary>Counts by review_status, for the tab badges.</summary>
    [HttpGet("counts")]
    public async Task<IActionResult> GetCounts()
    {
        using var conn = _db.CreateConnection();
        await conn.OpenAsync();
        using var cmd = conn.CreateCommand();
        cmd.CommandText =
            "SELECT review_status, COUNT(*) AS n FROM email_messages GROUP BY review_status";
        return Ok(await ReadRows(cmd));
    }

    /// <summary>
    /// Search job listings to (re)assign an email's matched job. Matches title/company.
    /// </summary>
    [HttpGet("jobs")]
    public async Task<IActionResult> SearchJobs([FromQuery] string q = "")
    {
        using var conn = _db.CreateConnection();
        await conn.OpenAsync();
        using var cmd = conn.CreateCommand();
        cmd.CommandText = @"
            SELECT j.id, j.company, j.title, k.status AS job_status
            FROM job_listings j
            LEFT JOIN kanban_jobs k ON k.job_listing_id = j.id
            WHERE (@q = '' OR j.company LIKE @like OR j.title LIKE @like)
            ORDER BY j.company, j.title
            LIMIT 50";
        cmd.Parameters.AddWithValue("@q", q ?? "");
        cmd.Parameters.AddWithValue("@like", $"%{q}%");
        return Ok(await ReadRows(cmd));
    }

    /// <summary>Marks an email irrelevant (drops it out of the pending queue).</summary>
    [HttpPatch("{id:int}/irrelevant")]
    public async Task<IActionResult> MarkIrrelevant(int id)
    {
        using var conn = _db.CreateConnection();
        await conn.OpenAsync();
        using var cmd = conn.CreateCommand();
        cmd.CommandText =
            "UPDATE email_messages SET review_status = 'irrelevant' WHERE id = @id";
        cmd.Parameters.AddWithValue("@id", id);
        var n = await cmd.ExecuteNonQueryAsync();
        if (n == 0) return NotFound(new { error = "email not found" });
        return Ok(new { message = "Marked irrelevant" });
    }

    /// <summary>Returns a resolved/irrelevant email to the pending queue.</summary>
    [HttpPatch("{id:int}/reopen")]
    public async Task<IActionResult> Reopen(int id)
    {
        using var conn = _db.CreateConnection();
        await conn.OpenAsync();
        using var cmd = conn.CreateCommand();
        cmd.CommandText =
            "UPDATE email_messages SET review_status = 'pending' WHERE id = @id";
        cmd.Parameters.AddWithValue("@id", id);
        var n = await cmd.ExecuteNonQueryAsync();
        if (n == 0) return NotFound(new { error = "email not found" });
        return Ok(new { message = "Reopened" });
    }

    /// <summary>Assigns (or clears, when job_listing_id is empty) the matched job.</summary>
    [HttpPatch("{id:int}/match")]
    public async Task<IActionResult> AssignJob(int id, [FromBody] Dictionary<string, string?> body)
    {
        var jobId = body?.GetValueOrDefault("job_listing_id");
        using var conn = _db.CreateConnection();
        await conn.OpenAsync();

        if (!string.IsNullOrWhiteSpace(jobId))
        {
            using var check = conn.CreateCommand();
            check.CommandText = "SELECT 1 FROM job_listings WHERE id = @j";
            check.Parameters.AddWithValue("@j", jobId);
            if (await check.ExecuteScalarAsync() is null)
                return BadRequest(new { error = "job_listing_id does not exist" });
        }

        using var cmd = conn.CreateCommand();
        cmd.CommandText = "UPDATE email_messages SET matched_job_id = @j WHERE id = @id";
        cmd.Parameters.AddWithValue("@j",
            string.IsNullOrWhiteSpace(jobId) ? DBNull.Value : jobId);
        cmd.Parameters.AddWithValue("@id", id);
        var n = await cmd.ExecuteNonQueryAsync();
        if (n == 0) return NotFound(new { error = "email not found" });
        return Ok(new { message = "Match updated", job_listing_id = jobId });
    }

    /// <summary>
    /// Applies an email's outcome to its matched job's kanban card, then marks the
    /// email resolved. outcome: 'rejection' | 'no_longer_accepting' | 'interview'.
    /// Writes a kanban_history row. Requires a matched job.
    /// </summary>
    [HttpPost("{id:int}/apply")]
    public async Task<IActionResult> ApplyToKanban(int id, [FromBody] Dictionary<string, string?> body)
    {
        var outcome = body?.GetValueOrDefault("outcome")?.Trim() ?? "";
        var ts = DateTime.UtcNow.ToString("yyyy-MM-ddTHH:mm:ssZ");

        string target;
        string? failType;
        switch (outcome)
        {
            case "rejection":
                target = "Failed"; failType = FailRejected; break;
            case "no_longer_accepting":
                target = "Failed"; failType = FailNoLonger; break;
            case "interview":
                target = "Interviewed"; failType = null; break;
            default:
                return BadRequest(new { error = $"invalid outcome '{outcome}'" });
        }

        using var conn = _db.CreateConnection();
        await conn.OpenAsync();

        // One transaction for the lookup, the kanban update, the history row and the
        // email-resolved update: all commit together or none do (disposed uncommitted = rollback).
        using var tx = conn.BeginTransaction();

        // Resolve the email's matched job -> its kanban row.
        using var lookup = conn.CreateCommand();
        lookup.Transaction = tx;
        lookup.CommandText = @"
            SELECT e.matched_job_id, k.id AS kanban_id, k.status AS cur_status, e.review_status
            FROM email_messages e
            LEFT JOIN kanban_jobs k ON k.job_listing_id = e.matched_job_id
            WHERE e.id = @id";
        lookup.Parameters.AddWithValue("@id", id);

        string? jobId = null; long kanbanId = 0; string? curStatus = null; string? reviewStatus = null;
        using (var reader = await lookup.ExecuteReaderAsync())
        {
            if (!await reader.ReadAsync())
                return NotFound(new { error = "email not found" });
            jobId = reader.IsDBNull(0) ? null : reader.GetString(0);
            kanbanId = reader.IsDBNull(1) ? 0 : reader.GetInt64(1);
            curStatus = reader.IsDBNull(2) ? null : reader.GetString(2);
            reviewStatus = reader.IsDBNull(3) ? null : reader.GetString(3);
        }

        // Idempotency guard: a retry or double-click on an already-resolved email writes nothing more.
        if (string.Equals(reviewStatus, "resolved", StringComparison.OrdinalIgnoreCase))
            return Ok(new { message = "Already applied", already_resolved = true, job_listing_id = jobId });

        if (string.IsNullOrEmpty(jobId))
            return BadRequest(new { error = "email has no matched job; assign one first" });
        if (kanbanId == 0)
            return BadRequest(new { error = "matched job has no kanban card" });

        // Update the kanban card.
        using (var upd = conn.CreateCommand())
        {
            upd.Transaction = tx;
            if (failType is not null)
            {
                upd.CommandText =
                    "UPDATE kanban_jobs SET status=@s, fail_type=@ft, updated_at=@ts WHERE id=@kid";
                upd.Parameters.AddWithValue("@ft", failType);
            }
            else
            {
                upd.CommandText =
                    "UPDATE kanban_jobs SET status=@s, updated_at=@ts WHERE id=@kid";
            }
            upd.Parameters.AddWithValue("@s", target);
            upd.Parameters.AddWithValue("@ts", ts);
            upd.Parameters.AddWithValue("@kid", kanbanId);
            await upd.ExecuteNonQueryAsync();
        }

        // History row.
        using (var hist = conn.CreateCommand())
        {
            hist.Transaction = tx;
            hist.CommandText =
                "INSERT INTO kanban_history (kanban_id, from_status, to_status, changed_at) " +
                "VALUES (@kid, @from, @to, @ts)";
            hist.Parameters.AddWithValue("@kid", kanbanId);
            hist.Parameters.AddWithValue("@from", (object?)curStatus ?? "");
            hist.Parameters.AddWithValue("@to", target);
            hist.Parameters.AddWithValue("@ts", ts);
            await hist.ExecuteNonQueryAsync();
        }

        // Mark the email resolved + applied.
        using (var done = conn.CreateCommand())
        {
            done.Transaction = tx;
            done.CommandText =
                "UPDATE email_messages SET review_status='resolved', applied_to_kanban=1 WHERE id=@id";
            done.Parameters.AddWithValue("@id", id);
            await done.ExecuteNonQueryAsync();
        }

        tx.Commit();   // reached only if every command above succeeded

        return Ok(new
        {
            message = "Applied to kanban",
            job_listing_id = jobId,
            from_status = curStatus,
            to_status = target,
            fail_type = failType,
        });
    }

    // ── helper ─────────────────────────────────────────────────────────────
    private static async Task<List<Dictionary<string, object?>>> ReadRows(SqliteCommand cmd)
    {
        var rows = new List<Dictionary<string, object?>>();
        using var reader = await cmd.ExecuteReaderAsync();
        while (await reader.ReadAsync())
        {
            var row = new Dictionary<string, object?>();
            for (int i = 0; i < reader.FieldCount; i++)
                row[reader.GetName(i)] = reader.IsDBNull(i) ? null : reader.GetValue(i);
            rows.Add(row);
        }
        return rows;
    }
}
