using Microsoft.AspNetCore.Mvc;
using Microsoft.Data.Sqlite;
using JobSearchAPI.Data;

namespace JobSearchAPI.Controllers;

[ApiController]
[Tags("Tracks")]
public class TracksController : ControllerBase
{
    private readonly JobSearchDatabase _db;

    public TracksController(JobSearchDatabase db)
    {
        _db = db;
    }

    /// <summary>
    /// Lists the search tracks (Core, Security, General, Drone) with how many applications each holds.
    /// </summary>
    [HttpGet("api/tracks")]
    public async Task<IActionResult> GetTracks()
    {
        using var conn = _db.CreateConnection();
        await conn.OpenAsync();

        using var cmd = conn.CreateCommand();
        cmd.CommandText = @"
            SELECT t.name, t.description, t.sort_order,
                   (SELECT COUNT(*) FROM kanban_jobs k WHERE k.track = t.name) AS application_count
            FROM tracks t
            ORDER BY t.sort_order, t.name";

        var tracks = new List<Dictionary<string, object?>>();
        using var reader = await cmd.ExecuteReaderAsync();
        while (await reader.ReadAsync())
        {
            var row = new Dictionary<string, object?>();
            for (int i = 0; i < reader.FieldCount; i++)
                row[reader.GetName(i)] = reader.IsDBNull(i) ? null : reader.GetValue(i);
            tracks.Add(row);
        }
        return Ok(tracks);
    }

    /// <summary>
    /// Moves one application (Kanban card) to another track.
    /// </summary>
    [HttpPatch("api/kanban/{id:int}/track")]
    public async Task<IActionResult> SetTrack(int id, [FromBody] Dictionary<string, string> body)
    {
        var track = body?.GetValueOrDefault("track")?.Trim();
        if (string.IsNullOrEmpty(track)) return BadRequest(new { error = "track is required" });

        using var conn = _db.CreateConnection();
        await conn.OpenAsync();

        using var check = conn.CreateCommand();
        check.CommandText = "SELECT COUNT(*) FROM tracks WHERE name = $t";
        check.Parameters.AddWithValue("$t", track);
        if (Convert.ToInt32(await check.ExecuteScalarAsync()) == 0)
            return BadRequest(new { error = $"Unknown track '{track}'" });

        using var cmd = conn.CreateCommand();
        cmd.CommandText = "UPDATE kanban_jobs SET track = $t WHERE id = $id";
        cmd.Parameters.AddWithValue("$t", track);
        cmd.Parameters.AddWithValue("$id", id);
        var rows = await cmd.ExecuteNonQueryAsync();
        return rows == 0
            ? NotFound(new { error = "Application not found" })
            : Ok(new { message = "Track updated", id, track });
    }
}
