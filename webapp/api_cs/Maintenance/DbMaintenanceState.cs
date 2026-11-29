using System.Text.Json;
using System.Text.Json.Serialization;
using JobSearchAPI.Data;

namespace JobSearchAPI.Maintenance;

/// <summary>
/// Contents of db_maintenance.json (lives next to jobs.db). Every database read/write
/// consults this file first; while dbDownForMaintenance is true the API refuses DB access.
/// </summary>
public sealed class DbMaintenanceFlag
{
    [JsonPropertyName("dbDownForMaintenance")] public bool DbDownForMaintenance { get; set; }
    /// <summary>"nightly", "backup", "integrity-failure", ... (empty when the DB is up).</summary>
    [JsonPropertyName("task")] public string Task { get; set; } = "";
    [JsonPropertyName("reason")] public string Reason { get; set; } = "";
    [JsonPropertyName("startedAt")] public string? StartedAt { get; set; }
    [JsonPropertyName("updatedAt")] public string? UpdatedAt { get; set; }
    [JsonPropertyName("setBy")] public string SetBy { get; set; } = "";
    /// <summary>
    /// Sticky flags survive an application restart (set when maintenance leaves the DB in a
    /// state a human must look at). Non-sticky flags are cleared on startup because a flag that
    /// is still set when nothing is running means the previous process died mid-task.
    /// </summary>
    [JsonPropertyName("sticky")] public bool Sticky { get; set; }
}

public sealed class DatabaseUnavailableException : Exception
{
    public DbMaintenanceFlag Flag { get; }
    public DatabaseUnavailableException(DbMaintenanceFlag flag)
        : base($"DB Down for maintenance ({flag.Task}): {flag.Reason}") => Flag = flag;
}

/// <summary>Reads and writes the maintenance flag file. Safe to call from any thread.</summary>
public sealed class DbMaintenanceState
{
    private static readonly JsonSerializerOptions JsonOpts = new() { WriteIndented = true };
    private readonly object _writeLock = new();
    private DbMaintenanceFlag _lastGood = new();

    public string DataDir { get; }
    public string StatePath { get; }

    public DbMaintenanceState(IConfiguration config)
    {
        var dbPath = JobSearchDatabase.ResolveDbPath(config);
        DataDir = Path.GetDirectoryName(dbPath)!;
        var configured = config["Maintenance:StateFile"];
        StatePath = string.IsNullOrWhiteSpace(configured)
            ? Path.Combine(DataDir, "db_maintenance.json")
            : Path.GetFullPath(configured);
        if (!File.Exists(StatePath)) Write(new DbMaintenanceFlag());
    }

    private static string Now() => DateTime.UtcNow.ToString("yyyy-MM-ddTHH:mm:ssZ");

    /// <summary>Reads the flag file from disk (called before every DB open).</summary>
    public DbMaintenanceFlag Read()
    {
        for (var attempt = 0; attempt < 3; attempt++)
        {
            try
            {
                using var fs = new FileStream(StatePath, FileMode.Open, FileAccess.Read,
                    FileShare.ReadWrite | FileShare.Delete);
                var flag = JsonSerializer.Deserialize<DbMaintenanceFlag>(fs) ?? new DbMaintenanceFlag();
                _lastGood = flag;
                return flag;
            }
            catch (FileNotFoundException) { return new DbMaintenanceFlag(); }
            catch (DirectoryNotFoundException) { return new DbMaintenanceFlag(); }
            catch (IOException) { Thread.Sleep(30); }          // writer is swapping the file
            catch (JsonException) { Thread.Sleep(30); }        // half-written; retry
        }
        return _lastGood;                                      // fall back to last good read
    }

    public bool IsDown() => Read().DbDownForMaintenance;

    public void ThrowIfDown()
    {
        var flag = Read();
        if (flag.DbDownForMaintenance) throw new DatabaseUnavailableException(flag);
    }

    public void SetDown(string task, string reason, string setBy, bool sticky = false)
    {
        Write(new DbMaintenanceFlag
        {
            DbDownForMaintenance = true,
            Task = task,
            Reason = reason,
            StartedAt = Now(),
            SetBy = setBy,
            Sticky = sticky,
        });
    }

    public void Clear() => Write(new DbMaintenanceFlag { SetBy = "cleared" });

    /// <summary>
    /// Called once at startup, before the schema check. Clears a non-sticky flag left by a
    /// process that died mid-task. Returns the flag that was cleared, or null.
    /// </summary>
    public DbMaintenanceFlag? RecoverOnStartup()
    {
        var flag = Read();
        if (!flag.DbDownForMaintenance || flag.Sticky) return null;
        Clear();
        return flag;
    }

    private void Write(DbMaintenanceFlag flag)
    {
        lock (_writeLock)
        {
            flag.UpdatedAt = Now();
            Directory.CreateDirectory(Path.GetDirectoryName(StatePath)!);
            var tmp = StatePath + ".tmp";
            File.WriteAllText(tmp, JsonSerializer.Serialize(flag, JsonOpts));
            File.Move(tmp, StatePath, overwrite: true);       // atomic swap
            _lastGood = flag;
        }
    }
}
