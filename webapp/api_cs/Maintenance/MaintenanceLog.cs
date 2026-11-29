using System.Text.Json;
using System.Text.Json.Serialization;

namespace JobSearchAPI.Maintenance;

public sealed class MaintenanceEntry
{
    [JsonPropertyName("id")] public long Id { get; set; }
    /// <summary>"backup" or "maintenance".</summary>
    [JsonPropertyName("type")] public string Type { get; set; } = "";
    /// <summary>"scheduled", "catch-up" or "manual".</summary>
    [JsonPropertyName("trigger")] public string Trigger { get; set; } = "";
    /// <summary>"running", "success", "failed" or "interrupted".</summary>
    [JsonPropertyName("status")] public string Status { get; set; } = "running";
    [JsonPropertyName("startedAt")] public string StartedAt { get; set; } = "";
    [JsonPropertyName("finishedAt")] public string? FinishedAt { get; set; }
    [JsonPropertyName("durationMs")] public long? DurationMs { get; set; }
    [JsonPropertyName("message")] public string Message { get; set; } = "";
    [JsonPropertyName("backupFile")] public string? BackupFile { get; set; }
    [JsonPropertyName("sizeBytes")] public long? SizeBytes { get; set; }
    [JsonPropertyName("details")] public Dictionary<string, string>? Details { get; set; }
}

/// <summary>
/// Backup/maintenance history. Stored in its own JSON file (db_maintenance_log.json) rather
/// than in jobs.db so it stays readable while the DB is down and survives a restore.
/// </summary>
public sealed class MaintenanceLog
{
    private const int MaxEntries = 1000;
    private static readonly JsonSerializerOptions JsonOpts = new() { WriteIndented = true };
    private readonly object _lock = new();
    private readonly string _path;
    private List<MaintenanceEntry> _entries = new();

    public MaintenanceLog(DbMaintenanceState state, IConfiguration config)
    {
        var configured = config["Maintenance:LogFile"];
        _path = string.IsNullOrWhiteSpace(configured)
            ? Path.Combine(state.DataDir, "db_maintenance_log.json")
            : Path.GetFullPath(configured);
        Load();
        // Anything still "running" at startup was killed mid-task.
        var changed = false;
        foreach (var e in _entries.Where(e => e.Status == "running"))
        {
            e.Status = "interrupted";
            e.Message = "Application stopped before this task finished.";
            changed = true;
        }
        if (changed) Save();
    }

    private static string Now() => DateTime.UtcNow.ToString("yyyy-MM-ddTHH:mm:ssZ");

    private void Load()
    {
        try
        {
            if (File.Exists(_path))
                _entries = JsonSerializer.Deserialize<List<MaintenanceEntry>>(File.ReadAllText(_path)) ?? new();
        }
        catch { _entries = new(); }
    }

    private void Save()
    {
        Directory.CreateDirectory(Path.GetDirectoryName(_path)!);
        var tmp = _path + ".tmp";
        File.WriteAllText(tmp, JsonSerializer.Serialize(_entries, JsonOpts));
        File.Move(tmp, _path, overwrite: true);
    }

    public MaintenanceEntry Start(string type, string trigger)
    {
        lock (_lock)
        {
            var entry = new MaintenanceEntry
            {
                Id = (_entries.Count == 0 ? 0 : _entries.Max(e => e.Id)) + 1,
                Type = type,
                Trigger = trigger,
                Status = "running",
                StartedAt = Now(),
            };
            _entries.Add(entry);
            if (_entries.Count > MaxEntries) _entries = _entries.Skip(_entries.Count - MaxEntries).ToList();
            Save();
            return entry;
        }
    }

    public void Finish(MaintenanceEntry entry, string status, string message,
        string? backupFile = null, long? sizeBytes = null, Dictionary<string, string>? details = null)
    {
        lock (_lock)
        {
            entry.Status = status;
            entry.Message = message;
            entry.FinishedAt = Now();
            entry.DurationMs = (long)(DateTimeOffset.Parse(entry.FinishedAt) - DateTimeOffset.Parse(entry.StartedAt)).TotalMilliseconds;
            entry.BackupFile = backupFile;
            entry.SizeBytes = sizeBytes;
            entry.Details = details;
            Save();
        }
    }

    /// <summary>Newest first.</summary>
    public List<MaintenanceEntry> Recent(int limit)
    {
        lock (_lock) return _entries.OrderByDescending(e => e.Id).Take(Math.Clamp(limit, 1, MaxEntries)).ToList();
    }

    public MaintenanceEntry? LastSuccess(string type)
    {
        lock (_lock) return _entries.Where(e => e.Type == type && e.Status == "success").OrderByDescending(e => e.Id).FirstOrDefault();
    }
}
