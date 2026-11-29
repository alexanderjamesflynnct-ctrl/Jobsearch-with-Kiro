using Microsoft.AspNetCore.Mvc;
using Microsoft.Data.Sqlite;
using JobSearchAPI.Data;

namespace JobSearchAPI.Controllers;

/// <summary>
/// CRM outreach — one row per touch to a contact (LinkedIn connect note, InMail,
/// email, phone, etc.). Tracks the message and its status through the funnel
/// (planned -> sent -> accepted/replied/no_response/bounced). Reads/writes the
/// outreach table in jobs.db.
/// </summary>
[ApiController]
[Route("api/[controller]")]
[Tags("Outreach")]
public class OutreachController : ControllerBase
{
    private readonly JobSearchDatabase _db;

    public OutreachController(JobSearchDatabase db)
    {
        _db = db;
    }

    // List projection: no message body (fetched per touch via GET api/Outreach/{id}).
    private const string SelectColumns =
        "id, contact_id, job_listing_id, channel, direction, status, subject, " +
        "sent_at, response_at, created_at, updated_at";

    // Detail projection: the list columns plus the full message body.
    private const string DetailColumns =
        "id, contact_id, job_listing_id, channel, direction, status, subject, body, " +
        "sent_at, response_at, created_at, updated_at";

    private const int MaxLogPage = 500;

    // Valid status values for the outreach funnel.
    private static readonly HashSet<string> ValidStatuses = new(StringComparer.OrdinalIgnoreCase)
    {
        "planned", "sent", "accepted", "replied", "no_response", "bounced"
    };

    /// <summary>
    /// Lists outreach touches, optionally filtered by contact or job listing.
    /// </summary>
    [HttpGet]
    public async Task<IActionResult> GetOutreach(
        [FromQuery(Name = "contact_id")] int? contactId = null,
        [FromQuery(Name = "job_listing_id")] string? jobListingId = null)
    {
        using var conn = _db.CreateConnection();
        await conn.OpenAsync();
        using var cmd = conn.CreateCommand();

        var sql = $"SELECT {SelectColumns} FROM outreach";
        var clauses = new List<string>();
        if (contactId.HasValue)
        {
            clauses.Add("contact_id = @cid");
            cmd.Parameters.AddWithValue("@cid", contactId.Value);
        }
        if (!string.IsNullOrWhiteSpace(jobListingId))
        {
            clauses.Add("job_listing_id = @jid");
            cmd.Parameters.AddWithValue("@jid", jobListingId);
        }
        if (clauses.Count > 0)
            sql += " WHERE " + string.Join(" AND ", clauses);
        sql += " ORDER BY created_at DESC";
        cmd.CommandText = sql;

        return Ok(await ReadRows(cmd));
    }

    /// <summary>One outreach touch including its full message body (the list omits it).</summary>
    [HttpGet("{id:int}")]
    public async Task<IActionResult> GetOutreachById(int id)
    {
        using var conn = _db.CreateConnection();
        await conn.OpenAsync();
        using var cmd = conn.CreateCommand();
        cmd.CommandText = $"SELECT {DetailColumns} FROM outreach WHERE id = @id";
        cmd.Parameters.AddWithValue("@id", id);
        var rows = await ReadRows(cmd);
        if (rows.Count == 0) return NotFound(new { error = "outreach not found" });
        return Ok(rows[0]);
    }

    /// <summary>
    /// Flat outreach log across all contacts/jobs — one row per touch, joined with
    /// the contact and the job. Powers the Outreach tab. Most recent activity first.
    /// Bounded: limit defaults to and is capped at 500; use offset to page.
    /// </summary>
    [HttpGet("log")]
    public async Task<IActionResult> GetOutreachLog(
        [FromQuery] int limit = MaxLogPage, [FromQuery] int offset = 0)
    {
        limit = Math.Clamp(limit, 1, MaxLogPage);
        offset = Math.Max(offset, 0);
        using var conn = _db.CreateConnection();
        await conn.OpenAsync();
        using var cmd = conn.CreateCommand();
        // ONE ROW PER CONTACT (not per touch). Each contact appears once; the row
        // summarizes their outreach: the most-recent touch's channel/status/dates
        // plus a total touch count. Contacts with no outreach show null outreach
        // fields (the UI treats null outreach_id as "not contacted yet"). The full
        // per-contact message history is loaded separately by the contact card.
        cmd.CommandText = @"
            SELECT last_o.id          AS outreach_id,
                   last_o.channel      AS channel,
                   last_o.direction    AS direction,
                   last_o.status       AS status,
                   last_o.sent_at      AS sent_at,
                   last_o.response_at  AS response_at,
                   last_o.created_at   AS created_at,
                   (SELECT COUNT(*) FROM outreach o2 WHERE o2.contact_id = c.id) AS touch_count,
                   c.id             AS contact_id,
                   c.full_name      AS contact_name,
                   c.role           AS contact_role,
                   c.linkedin_url   AS contact_linkedin,
                   c.company        AS company,
                   c.job_listing_id AS contact_job_id,
                   j.id             AS job_listing_id,
                   j.title          AS job_title,
                   j.url            AS job_url,
                   k.status         AS job_status
            FROM contacts c
            LEFT JOIN outreach last_o
                ON last_o.id = (
                    SELECT o3.id FROM outreach o3
                    WHERE o3.contact_id = c.id
                    ORDER BY COALESCE(o3.sent_at, o3.created_at) DESC, o3.id DESC
                    LIMIT 1
                )
            LEFT JOIN job_listings j ON j.id = COALESCE(last_o.job_listing_id, c.job_listing_id)
            LEFT JOIN kanban_jobs k  ON k.job_listing_id = j.id
            ORDER BY (last_o.id IS NULL) DESC,
                     COALESCE(last_o.sent_at, last_o.created_at, c.created_at) DESC
            LIMIT @limit OFFSET @offset";
        cmd.Parameters.AddWithValue("@limit", limit);
        cmd.Parameters.AddWithValue("@offset", offset);

        return Ok(await ReadRows(cmd));
    }

    /// <summary>
    /// Creates an outreach touch. contact_id and channel are required.
    /// direction defaults to 'outbound', status to 'planned'.
    /// </summary>
    [HttpPost]
    public async Task<IActionResult> CreateOutreach([FromBody] Dictionary<string, string?> body)
    {
        if (body is null)
            return BadRequest(new { error = "body required" });

        if (!int.TryParse(body.GetValueOrDefault("contact_id"), out var contactId) || contactId <= 0)
            return BadRequest(new { error = "contact_id (int) is required" });

        var channel = body.GetValueOrDefault("channel")?.Trim() ?? "";
        if (string.IsNullOrEmpty(channel))
            return BadRequest(new { error = "channel is required" });

        var direction = body.GetValueOrDefault("direction")?.Trim();
        if (string.IsNullOrEmpty(direction)) direction = "outbound";

        var status = body.GetValueOrDefault("status")?.Trim();
        if (string.IsNullOrEmpty(status)) status = "planned";
        if (!ValidStatuses.Contains(status))
            return BadRequest(new { error = $"invalid status '{status}'" });

        var ts = DateTime.UtcNow.ToString("yyyy-MM-ddTHH:mm:ssZ");

        using var conn = _db.CreateConnection();
        await conn.OpenAsync();

        // Verify the contact exists (FK integrity, clearer error than a constraint failure).
        using (var check = conn.CreateCommand())
        {
            check.CommandText = "SELECT 1 FROM contacts WHERE id = @cid";
            check.Parameters.AddWithValue("@cid", contactId);
            if (await check.ExecuteScalarAsync() is null)
                return BadRequest(new { error = "contact_id does not exist" });
        }

        using var cmd = conn.CreateCommand();
        cmd.CommandText = @"
            INSERT INTO outreach
                (contact_id, job_listing_id, channel, direction, status, subject, body,
                 sent_at, response_at, created_at, updated_at)
            VALUES
                (@contact_id, @job_listing_id, @channel, @direction, @status, @subject, @body,
                 @sent_at, @response_at, @created_at, @updated_at);
            SELECT last_insert_rowid();";

        cmd.Parameters.AddWithValue("@contact_id", contactId);
        AddOptional(cmd, "@job_listing_id", body.GetValueOrDefault("job_listing_id"));
        cmd.Parameters.AddWithValue("@channel", channel);
        cmd.Parameters.AddWithValue("@direction", direction);
        cmd.Parameters.AddWithValue("@status", status);
        AddOptional(cmd, "@subject", body.GetValueOrDefault("subject"));
        AddOptional(cmd, "@body", body.GetValueOrDefault("body"));
        // If created directly as 'sent', stamp sent_at now.
        AddOptional(cmd, "@sent_at", status.Equals("sent", StringComparison.OrdinalIgnoreCase) ? ts : null);
        AddOptional(cmd, "@response_at", null);
        cmd.Parameters.AddWithValue("@created_at", ts);
        cmd.Parameters.AddWithValue("@updated_at", ts);

        var newId = (long)(await cmd.ExecuteScalarAsync() ?? 0L);
        return Ok(new { id = newId, message = "Outreach created", status, created_at = ts });
    }

    /// <summary>
    /// Updates the status of an outreach touch. Stamps sent_at when moving to 'sent'
    /// (if not already stamped), and response_at when moving to 'accepted'/'replied'.
    /// </summary>
    [HttpPatch("{id:int}/status")]
    public async Task<IActionResult> UpdateStatus(int id, [FromBody] Dictionary<string, string> body)
    {
        var status = body?.GetValueOrDefault("status")?.Trim() ?? "";
        if (string.IsNullOrEmpty(status))
            return BadRequest(new { error = "status required" });
        if (!ValidStatuses.Contains(status))
            return BadRequest(new { error = $"invalid status '{status}'" });

        var ts = DateTime.UtcNow.ToString("yyyy-MM-ddTHH:mm:ssZ");
        using var conn = _db.CreateConnection();
        await conn.OpenAsync();

        using var cmd = conn.CreateCommand();
        // COALESCE keeps an existing sent_at; sets it only on first move to 'sent'.
        // response_at is set when the status reflects a reply/acceptance.
        cmd.CommandText = @"
            UPDATE outreach
            SET status = @status,
                sent_at = CASE WHEN @status = 'sent' THEN COALESCE(sent_at, @ts) ELSE sent_at END,
                response_at = CASE WHEN @status IN ('accepted','replied') THEN COALESCE(response_at, @ts) ELSE response_at END,
                updated_at = @ts
            WHERE id = @id";
        cmd.Parameters.AddWithValue("@status", status.ToLowerInvariant());
        cmd.Parameters.AddWithValue("@ts", ts);
        cmd.Parameters.AddWithValue("@id", id);

        var affected = await cmd.ExecuteNonQueryAsync();
        if (affected == 0) return NotFound(new { error = "outreach not found" });
        return Ok(new { message = "Outreach updated", status, updated_at = ts });
    }

    // ── helpers ──────────────────────────────────────────────────────────────

    private static void AddOptional(SqliteCommand cmd, string name, string? value)
    {
        cmd.Parameters.AddWithValue(name, string.IsNullOrEmpty(value) ? DBNull.Value : value);
    }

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
