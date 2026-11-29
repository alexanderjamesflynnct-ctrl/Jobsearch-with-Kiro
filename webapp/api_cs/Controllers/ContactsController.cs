using Microsoft.AspNetCore.Mvc;
using Microsoft.Data.Sqlite;
using JobSearchAPI.Data;

namespace JobSearchAPI.Controllers;

/// <summary>
/// CRM contacts — people at companies (recruiters, hiring managers, team members,
/// referrals) that outreach is directed at. Anchored by company, optionally linked
/// to a specific job_listing. Reads/writes the contacts table in jobs.db.
/// </summary>
[ApiController]
[Route("api/[controller]")]
[Tags("Contacts")]
public class ContactsController : ControllerBase
{
    private readonly JobSearchDatabase _db;

    public ContactsController(JobSearchDatabase db)
    {
        _db = db;
    }

    private const string SelectColumns =
        "id, full_name, first_name, last_name, title, company, job_listing_id, role, " +
        "linkedin_url, email, phone, location, source, connection_hook, notes, " +
        "created_at, updated_at";

    /// <summary>
    /// Lists contacts, optionally filtered by company or job listing id.
    /// </summary>
    [HttpGet]
    public async Task<IActionResult> GetContacts(
        [FromQuery] string? company = null,
        [FromQuery(Name = "job_listing_id")] string? jobListingId = null)
    {
        using var conn = _db.CreateConnection();
        await conn.OpenAsync();
        using var cmd = conn.CreateCommand();

        var sql = $"SELECT {SelectColumns} FROM contacts";
        var clauses = new List<string>();
        if (!string.IsNullOrWhiteSpace(company))
        {
            clauses.Add("company = @company");
            cmd.Parameters.AddWithValue("@company", company);
        }
        if (!string.IsNullOrWhiteSpace(jobListingId))
        {
            clauses.Add("job_listing_id = @jid");
            cmd.Parameters.AddWithValue("@jid", jobListingId);
        }
        if (clauses.Count > 0)
            sql += " WHERE " + string.Join(" AND ", clauses);
        sql += " ORDER BY full_name";
        cmd.CommandText = sql;

        return Ok(await ReadRows(cmd));
    }

    /// <summary>
    /// Gets a single contact by id.
    /// </summary>
    [HttpGet("{id:int}")]
    public async Task<IActionResult> GetContact(int id)
    {
        using var conn = _db.CreateConnection();
        await conn.OpenAsync();
        using var cmd = conn.CreateCommand();
        cmd.CommandText = $"SELECT {SelectColumns} FROM contacts WHERE id = @id";
        cmd.Parameters.AddWithValue("@id", id);

        var rows = await ReadRows(cmd);
        if (rows.Count == 0) return NotFound(new { error = "contact not found" });
        return Ok(rows[0]);
    }

    /// <summary>
    /// Creates a contact. full_name is required; everything else is optional.
    /// </summary>
    [HttpPost]
    public async Task<IActionResult> CreateContact([FromBody] Dictionary<string, string?> body)
    {
        var fullName = body?.GetValueOrDefault("full_name")?.Trim() ?? "";
        if (string.IsNullOrEmpty(fullName))
            return BadRequest(new { error = "full_name is required" });

        var ts = DateTime.UtcNow.ToString("yyyy-MM-ddTHH:mm:ssZ");
        using var conn = _db.CreateConnection();
        await conn.OpenAsync();
        using var cmd = conn.CreateCommand();
        cmd.CommandText = @"
            INSERT INTO contacts
                (full_name, first_name, last_name, title, company, job_listing_id, role,
                 linkedin_url, email, phone, location, source, connection_hook, notes,
                 created_at, updated_at)
            VALUES
                (@full_name, @first_name, @last_name, @title, @company, @job_listing_id, @role,
                 @linkedin_url, @email, @phone, @location, @source, @connection_hook, @notes,
                 @created_at, @updated_at);
            SELECT last_insert_rowid();";

        AddOptional(cmd, "@full_name", fullName);
        AddOptional(cmd, "@first_name", body?.GetValueOrDefault("first_name"));
        AddOptional(cmd, "@last_name", body?.GetValueOrDefault("last_name"));
        AddOptional(cmd, "@title", body?.GetValueOrDefault("title"));
        AddOptional(cmd, "@company", body?.GetValueOrDefault("company"));
        AddOptional(cmd, "@job_listing_id", body?.GetValueOrDefault("job_listing_id"));
        AddOptional(cmd, "@role", body?.GetValueOrDefault("role"));
        AddOptional(cmd, "@linkedin_url", body?.GetValueOrDefault("linkedin_url"));
        AddOptional(cmd, "@email", body?.GetValueOrDefault("email"));
        AddOptional(cmd, "@phone", body?.GetValueOrDefault("phone"));
        AddOptional(cmd, "@location", body?.GetValueOrDefault("location"));
        AddOptional(cmd, "@source", body?.GetValueOrDefault("source"));
        AddOptional(cmd, "@connection_hook", body?.GetValueOrDefault("connection_hook"));
        AddOptional(cmd, "@notes", body?.GetValueOrDefault("notes"));
        cmd.Parameters.AddWithValue("@created_at", ts);
        cmd.Parameters.AddWithValue("@updated_at", ts);

        var newId = (long)(await cmd.ExecuteScalarAsync() ?? 0L);
        return Ok(new { id = newId, message = "Contact created", created_at = ts });
    }

    /// <summary>
    /// Updates the editable fields of a contact. Only provided fields are changed.
    /// </summary>
    [HttpPatch("{id:int}")]
    public async Task<IActionResult> UpdateContact(int id, [FromBody] Dictionary<string, string?> body)
    {
        if (body is null || body.Count == 0)
            return BadRequest(new { error = "no fields to update" });

        var editable = new[]
        {
            "full_name", "first_name", "last_name", "title", "company", "job_listing_id",
            "role", "linkedin_url", "email", "phone", "location", "source",
            "connection_hook", "notes"
        };

        using var conn = _db.CreateConnection();
        await conn.OpenAsync();
        using var cmd = conn.CreateCommand();

        var sets = new List<string>();
        foreach (var field in editable)
        {
            if (body.ContainsKey(field))
            {
                sets.Add($"{field} = @{field}");
                AddOptional(cmd, $"@{field}", body[field]);
            }
        }
        if (sets.Count == 0)
            return BadRequest(new { error = "no recognized fields to update" });

        var ts = DateTime.UtcNow.ToString("yyyy-MM-ddTHH:mm:ssZ");
        sets.Add("updated_at = @updated_at");
        cmd.Parameters.AddWithValue("@updated_at", ts);
        cmd.Parameters.AddWithValue("@id", id);
        cmd.CommandText = $"UPDATE contacts SET {string.Join(", ", sets)} WHERE id = @id";

        var affected = await cmd.ExecuteNonQueryAsync();
        if (affected == 0) return NotFound(new { error = "contact not found" });
        return Ok(new { message = "Contact updated", updated_at = ts });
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
