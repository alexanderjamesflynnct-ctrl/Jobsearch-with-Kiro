using Microsoft.AspNetCore.Mvc;
using Microsoft.Data.Sqlite;
using JobSearchAPI.Data;

namespace JobSearchAPI.Controllers;

[ApiController]
[Route("api/[controller]")]
[Tags("Jobs")]
public class JobsController : ControllerBase
{
    private readonly JobSearchDatabase _db;

    public JobsController(JobSearchDatabase db)
    {
        _db = db;
    }

    [HttpGet]
    public async Task<IActionResult> GetJobs(
        string? keywords, string? country, string? source,
        string? job_type, string? is_remote, string? state,
        string? sort, string? order, string? track = null, int page = 1, int per_page = 25)
    {
        var clauses = new List<string>();
        var parms = new Dictionary<string, object>();

        if (!string.IsNullOrWhiteSpace(keywords))
        {
            clauses.Add("(title LIKE $kw OR company LIKE $kw OR EXISTS (SELECT 1 FROM job_descriptions d WHERE d.job_id = job_listings.id AND d.description LIKE $kw))");
            parms["$kw"] = $"%{keywords}%";
        }
        if (!string.IsNullOrWhiteSpace(country)) { clauses.Add("country = $country"); parms["$country"] = country; }
        if (!string.IsNullOrWhiteSpace(source)) { clauses.Add("source = $source"); parms["$source"] = source; }
        if (!string.IsNullOrWhiteSpace(job_type)) { clauses.Add("job_type LIKE $jtype"); parms["$jtype"] = $"%{job_type}%"; }
        if (!string.IsNullOrWhiteSpace(is_remote)) { clauses.Add("is_remote = $is_remote"); parms["$is_remote"] = is_remote; }
        if (!string.IsNullOrWhiteSpace(state)) { clauses.Add("state = $state"); parms["$state"] = state; }
        if (!string.IsNullOrWhiteSpace(track))
        {
            // Listings with no Kanban card yet count as the default track (Core).
            clauses.Add(track == "Core"
                ? "(id IN (SELECT job_listing_id FROM kanban_jobs WHERE track = $track) OR id NOT IN (SELECT job_listing_id FROM kanban_jobs))"
                : "id IN (SELECT job_listing_id FROM kanban_jobs WHERE track = $track)");
            parms["$track"] = track;
        }

        var where = clauses.Count > 0 ? "WHERE " + string.Join(" AND ", clauses) : "";
        var col = sort switch { "date_posted" or "title" or "company" or "country" or "salary" or "source" or "state" or "job_type" => sort, _ => "searched_at" };
        var dir = order?.ToLower() == "asc" ? "ASC" : "DESC";
        var offset = (page - 1) * per_page;

        using var conn = _db.CreateConnection();
        conn.Open();

        using var countCmd = conn.CreateCommand();
        countCmd.CommandText = $"SELECT COUNT(*) FROM job_listings {where}";
        foreach (var (k, v) in parms) countCmd.Parameters.AddWithValue(k, v);
        var total = Convert.ToInt32(countCmd.ExecuteScalar());

        using var cmd = conn.CreateCommand();
        // Standard #151: no SELECT *. The (large) description is NOT returned in the list;
        // the UI fetches it on demand from GET api/Jobs/{id}/description. has_description is a
        // primary-key existence check on job_descriptions (rows exist only for non-empty text).
        cmd.CommandText = $@"SELECT id, search_id, searched_at, date_posted, country, title, company, location,
                   city, state, job_type, salary, salary_min, salary_max, url, source, is_remote,
                   EXISTS (SELECT 1 FROM job_descriptions d WHERE d.job_id = job_listings.id) AS has_description
            FROM job_listings {where} ORDER BY {col} {dir} LIMIT $limit OFFSET $offset";
        foreach (var (k, v) in parms) cmd.Parameters.AddWithValue(k, v);
        cmd.Parameters.AddWithValue("$limit", per_page);
        cmd.Parameters.AddWithValue("$offset", offset);

        var jobs = new List<Dictionary<string, object?>>();
        using var reader = cmd.ExecuteReader();
        while (reader.Read())
        {
            var row = new Dictionary<string, object?>();
            for (int i = 0; i < reader.FieldCount; i++)
                row[reader.GetName(i)] = reader.IsDBNull(i) ? null : reader.GetValue(i);
            jobs.Add(row);
        }
        return Ok(new { total, page, per_page, jobs });
    }

    /// <summary>Full job description for one listing (loaded only when a row is expanded).</summary>
    [HttpGet("{id}/description")]
    public async Task<IActionResult> GetDescription(string id)
    {
        using var conn = _db.CreateConnection();
        await conn.OpenAsync();
        using var cmd = conn.CreateCommand();
        // LEFT JOIN anchored on job_listings: a job with no description row still resolves (description "").
        cmd.CommandText = "SELECT d.description FROM job_listings j LEFT JOIN job_descriptions d ON d.job_id = j.id WHERE j.id = $id";
        cmd.Parameters.AddWithValue("$id", id);
        using var reader = await cmd.ExecuteReaderAsync();
        if (!await reader.ReadAsync()) return NotFound(new { error = "job not found" });
        return Ok(new { id, description = reader.IsDBNull(0) ? "" : reader.GetString(0) });
    }

    [HttpDelete("{id}")]
    public async Task<IActionResult> DeleteJob(string id)
    {
        using var conn = _db.CreateConnection();
        conn.Open();

        // Keep CRM data: detach contacts, outreach and email matches from this listing (and interview-log
        // entries from its card) instead of letting them block the delete with a FOREIGN KEY error.
        foreach (var sql in new[]
        {
            "UPDATE contacts SET job_listing_id = NULL WHERE job_listing_id = $id",
            "UPDATE outreach SET job_listing_id = NULL WHERE job_listing_id = $id",
            "UPDATE email_messages SET matched_job_id = NULL WHERE matched_job_id = $id",
            "UPDATE interview_log SET kanban_id = NULL WHERE kanban_id IN (SELECT id FROM kanban_jobs WHERE job_listing_id = $id)"
        })
        {
            using var detach = conn.CreateCommand();
            detach.CommandText = sql;
            detach.Parameters.AddWithValue("$id", id);
            detach.ExecuteNonQuery();
        }

        using var notesCmd = conn.CreateCommand();
        notesCmd.CommandText = "DELETE FROM kanban_notes WHERE kanban_id IN (SELECT id FROM kanban_jobs WHERE job_listing_id = $id)";
        notesCmd.Parameters.AddWithValue("$id", id);
        notesCmd.ExecuteNonQuery();

        using var histCmd = conn.CreateCommand();
        histCmd.CommandText = "DELETE FROM kanban_history WHERE kanban_id IN (SELECT id FROM kanban_jobs WHERE job_listing_id = $id)";
        histCmd.Parameters.AddWithValue("$id", id);
        histCmd.ExecuteNonQuery();

        // job_timers also FK-references kanban_jobs(id) — must be cleared before deleting the
        // kanban row, or the kanban delete violates the FK. This is why deleting a tile only failed
        // AFTER the timer had been used (an unused tile has no job_timers rows).
        using var timersCmd = conn.CreateCommand();
        timersCmd.CommandText = "DELETE FROM job_timers WHERE kanban_id IN (SELECT id FROM kanban_jobs WHERE job_listing_id = $id)";
        timersCmd.Parameters.AddWithValue("$id", id);
        timersCmd.ExecuteNonQuery();

        using var kanbanCmd = conn.CreateCommand();
        kanbanCmd.CommandText = "DELETE FROM kanban_jobs WHERE job_listing_id = $id";
        kanbanCmd.Parameters.AddWithValue("$id", id);
        kanbanCmd.ExecuteNonQuery();

        using var descCmd = conn.CreateCommand();
        descCmd.CommandText = "DELETE FROM job_descriptions WHERE job_id = $id";
        descCmd.Parameters.AddWithValue("$id", id);
        descCmd.ExecuteNonQuery();

        using var cmd = conn.CreateCommand();
        cmd.CommandText = "DELETE FROM job_listings WHERE id = $id";
        cmd.Parameters.AddWithValue("$id", id);
        var rows = cmd.ExecuteNonQuery();
        return rows > 0 ? Ok(new { message = "Deleted" }) : NotFound();
    }

    [HttpPatch("{id}/country")]
    public async Task<IActionResult> UpdateCountry(string id, [FromBody] Dictionary<string, string> body)
    {
        var country = body?.GetValueOrDefault("country")?.Trim() ?? "";
        if (string.IsNullOrEmpty(country)) return BadRequest(new { error = "country is required" });

        using var conn = _db.CreateConnection();
        conn.Open();
        using var cmd = conn.CreateCommand();
        cmd.CommandText = "UPDATE job_listings SET country = $country WHERE id = $id";
        cmd.Parameters.AddWithValue("$country", country);
        cmd.Parameters.AddWithValue("$id", id);
        cmd.ExecuteNonQuery();
        return Ok(new { message = "Updated" });
    }

    [HttpPost("manual")]
    public async Task<IActionResult> AddManualJob([FromBody] Dictionary<string, string> body)
    {
        if (body == null) return BadRequest(new { error = "Body required" });

        var id = $"manual_{Guid.NewGuid():N}".Substring(0, 20);
        var now = DateTime.UtcNow.ToString("yyyy-MM-ddTHH:mm:ssZ");
        var title = body.GetValueOrDefault("title")?.Trim() ?? "";
        var company = body.GetValueOrDefault("company")?.Trim() ?? "";
        var location = body.GetValueOrDefault("location")?.Trim() ?? "";
        var city = body.GetValueOrDefault("city")?.Trim() ?? "";
        var st = body.GetValueOrDefault("state")?.Trim() ?? "";
        var ctry = body.GetValueOrDefault("country")?.Trim() ?? "";
        var jobType = body.GetValueOrDefault("job_type")?.Trim() ?? "";
        var salary = body.GetValueOrDefault("salary")?.Trim() ?? "";
        var url = body.GetValueOrDefault("url")?.Trim() ?? "";
        var src = body.GetValueOrDefault("source")?.Trim() ?? "manual";
        var isRemote = body.GetValueOrDefault("is_remote")?.Trim() ?? "";
        var desc = body.GetValueOrDefault("description")?.Trim() ?? "";
        var track = body.GetValueOrDefault("track")?.Trim();
        if (string.IsNullOrEmpty(track)) track = "Core";

        using var conn = _db.CreateConnection();
        conn.Open();

        using var trackCheck = conn.CreateCommand();
        trackCheck.CommandText = "SELECT COUNT(*) FROM tracks WHERE name = $track";
        trackCheck.Parameters.AddWithValue("$track", track);
        if (Convert.ToInt32(trackCheck.ExecuteScalar()) == 0)
            return BadRequest(new { error = $"Unknown track '{track}'" });

        // One transaction: the listing, its description row and its Kanban card are all written or none are.
        using var tx = conn.BeginTransaction();

        using var searchCmd = conn.CreateCommand();
        searchCmd.Transaction = tx;
        searchCmd.CommandText = "INSERT INTO searches (searched_at, keywords, location, country, track) VALUES ($at, 'Manual Entry', '', $country, $track)";
        searchCmd.Parameters.AddWithValue("$at", now);
        searchCmd.Parameters.AddWithValue("$country", ctry);
        searchCmd.Parameters.AddWithValue("$track", track);
        searchCmd.ExecuteNonQuery();

        using var lastIdCmd = conn.CreateCommand();
        lastIdCmd.CommandText = "SELECT last_insert_rowid()";
        var searchId = Convert.ToInt64(lastIdCmd.ExecuteScalar());

        using var cmd = conn.CreateCommand();
        cmd.Transaction = tx;
        cmd.CommandText = "INSERT INTO job_listings (id, search_id, searched_at, date_posted, country, title, company, location, city, state, job_type, salary, url, source, is_remote) VALUES ($id, $sid, $at, $at, $country, $title, $company, $loc, $city, $state, $jtype, $salary, $url, $source, $remote)";
        cmd.Parameters.AddWithValue("$id", id);
        cmd.Parameters.AddWithValue("$sid", searchId);
        cmd.Parameters.AddWithValue("$at", now);
        cmd.Parameters.AddWithValue("$country", ctry);
        cmd.Parameters.AddWithValue("$title", title);
        cmd.Parameters.AddWithValue("$company", company);
        cmd.Parameters.AddWithValue("$loc", location);
        cmd.Parameters.AddWithValue("$city", city);
        cmd.Parameters.AddWithValue("$state", st);
        cmd.Parameters.AddWithValue("$jtype", jobType);
        cmd.Parameters.AddWithValue("$salary", salary);
        cmd.Parameters.AddWithValue("$url", url);
        cmd.Parameters.AddWithValue("$source", src);
        cmd.Parameters.AddWithValue("$remote", string.IsNullOrEmpty(isRemote) ? DBNull.Value : isRemote);
        cmd.ExecuteNonQuery();

        if (!string.IsNullOrEmpty(desc))
        {
            using var descCmd = conn.CreateCommand();
            descCmd.Transaction = tx;
            descCmd.CommandText = "INSERT INTO job_descriptions (job_id, description) VALUES ($id, $desc) ON CONFLICT(job_id) DO UPDATE SET description = excluded.description";
            descCmd.Parameters.AddWithValue("$id", id);
            descCmd.Parameters.AddWithValue("$desc", desc);
            descCmd.ExecuteNonQuery();
        }

        using var kanbanCmd = conn.CreateCommand();
        kanbanCmd.Transaction = tx;
        kanbanCmd.CommandText = "INSERT INTO kanban_jobs (job_listing_id, status, updated_at, track) VALUES ($id, 'Searched/Found', $at, $track)";
        kanbanCmd.Parameters.AddWithValue("$id", id);
        kanbanCmd.Parameters.AddWithValue("$at", now);
        kanbanCmd.Parameters.AddWithValue("$track", track);
        kanbanCmd.ExecuteNonQuery();

        tx.Commit();   // without this the whole insert rolls back when the connection is disposed
        return Ok(new { message = "Job added", id });
    }

    [HttpGet("lookup/countries")]
    public async Task<IActionResult> GetCountries() => await GetDistinctList("country");

    [HttpGet("lookup/sources")]
    public async Task<IActionResult> GetSources() => await GetDistinctList("source");

    [HttpGet("lookup/job-types")]
    public async Task<IActionResult> GetJobTypes() => await GetDistinctList("job_type");

    [HttpGet("lookup/states")]
    public async Task<IActionResult> GetStates() => await GetDistinctList("state");

    [HttpDelete("stale")]
    public async Task<IActionResult> DeleteStaleJobs()
    {
        using var conn = _db.CreateConnection();
        conn.Open();

        using var findCmd = conn.CreateCommand();
        findCmd.CommandText = "SELECT k.id, k.job_listing_id FROM kanban_jobs k WHERE k.status = 'Searched/Found' AND k.id NOT IN (SELECT DISTINCT kanban_id FROM kanban_history)";
        
        var stale = new List<(int kanbanId, string jobId)>();
        using (var reader = findCmd.ExecuteReader())
        {
            while (reader.Read()) stale.Add((reader.GetInt32(0), reader.GetString(1)));
        }

        if (stale.Count == 0) return Ok(new { message = "No stale jobs found", deleted = 0 });

        foreach (var (kanbanId, jobId) in stale)
        {
            // Detach CRM rows first so they do not block the delete with a FOREIGN KEY error.
            foreach (var sql in new[]
            {
                "UPDATE contacts SET job_listing_id = NULL WHERE job_listing_id = $jid",
                "UPDATE outreach SET job_listing_id = NULL WHERE job_listing_id = $jid",
                "UPDATE email_messages SET matched_job_id = NULL WHERE matched_job_id = $jid",
                "UPDATE interview_log SET kanban_id = NULL WHERE kanban_id = $kid"
            })
            {
                using var detach = conn.CreateCommand();
                detach.CommandText = sql;
                if (sql.Contains("$jid")) detach.Parameters.AddWithValue("$jid", jobId);
                if (sql.Contains("$kid")) detach.Parameters.AddWithValue("$kid", kanbanId);
                detach.ExecuteNonQuery();
            }

            using var n = conn.CreateCommand();
            n.CommandText = "DELETE FROM kanban_notes WHERE kanban_id = $kid";
            n.Parameters.AddWithValue("$kid", kanbanId);
            n.ExecuteNonQuery();

            // Clear ALL children that FK-reference kanban_jobs(id) before deleting the kanban row:
            // kanban_history and job_timers (same FK hazard as the single-tile delete above).
            using var h = conn.CreateCommand();
            h.CommandText = "DELETE FROM kanban_history WHERE kanban_id = $kid";
            h.Parameters.AddWithValue("$kid", kanbanId);
            h.ExecuteNonQuery();

            using var t = conn.CreateCommand();
            t.CommandText = "DELETE FROM job_timers WHERE kanban_id = $kid";
            t.Parameters.AddWithValue("$kid", kanbanId);
            t.ExecuteNonQuery();

            using var k = conn.CreateCommand();
            k.CommandText = "DELETE FROM kanban_jobs WHERE id = $kid";
            k.Parameters.AddWithValue("$kid", kanbanId);
            k.ExecuteNonQuery();

            using var jd = conn.CreateCommand();
            jd.CommandText = "DELETE FROM job_descriptions WHERE job_id = $jid";
            jd.Parameters.AddWithValue("$jid", jobId);
            jd.ExecuteNonQuery();

            using var j = conn.CreateCommand();
            j.CommandText = "DELETE FROM job_listings WHERE id = $jid";
            j.Parameters.AddWithValue("$jid", jobId);
            j.ExecuteNonQuery();
        }

        return Ok(new { message = $"Deleted {stale.Count} stale job(s)", deleted = stale.Count });
    }

    private async Task<IActionResult> GetDistinctList(string column)
    {
        using var conn = _db.CreateConnection();
        conn.Open();
        using var cmd = conn.CreateCommand();
        cmd.CommandText = $"SELECT DISTINCT {column} FROM job_listings WHERE {column} IS NOT NULL AND {column} != '' ORDER BY {column}";
        var list = new List<string>();
        using var reader = cmd.ExecuteReader();
        while (reader.Read()) list.Add(reader.GetString(0));
        return Ok(list);
    }
}