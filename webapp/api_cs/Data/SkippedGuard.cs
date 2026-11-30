using Microsoft.Data.Sqlite;

namespace JobSearchAPI.Data;

/// <summary>
/// Keeps the Skipped status from ever overlapping Applied. A card that is, or ever was, applied to
/// (or is in progress) can never be moved to Skipped. A Skipped card CAN later be moved to Applied,
/// because a card has exactly one status. The same rule is enforced in the database by the trigger
/// trg_kanban_skipped_never_applied, so no code path can bypass it.
/// </summary>
public static class SkippedGuard
{
    private static readonly string[] ProtectedStatuses = { "Applied", "Interviewed", "Accepted Job" };

    /// <summary>True when the card must NOT be moved to Skipped.</summary>
    public static async Task<bool> BlocksAsync(SqliteConnection conn, int kanbanId)
    {
        using var cmd = conn.CreateCommand();
        cmd.CommandText = "SELECT status FROM kanban_jobs WHERE id = @id";
        cmd.Parameters.AddWithValue("@id", kanbanId);
        var status = (await cmd.ExecuteScalarAsync())?.ToString();
        if (status == null) return false; // unknown card: let the caller return NotFound
        if (Array.IndexOf(ProtectedStatuses, status) >= 0) return true;

        using var hist = conn.CreateCommand();
        hist.CommandText = "SELECT EXISTS (SELECT 1 FROM kanban_history WHERE kanban_id = @id AND to_status = 'Applied')";
        hist.Parameters.AddWithValue("@id", kanbanId);
        return Convert.ToInt64(await hist.ExecuteScalarAsync()) == 1;
    }
}
