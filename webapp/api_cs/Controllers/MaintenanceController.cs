using JobSearchAPI.Maintenance;
using Microsoft.AspNetCore.Mvc;

namespace JobSearchAPI.Controllers;

[ApiController]
[Route("api/[controller]")]
public class MaintenanceController : ControllerBase
{
    private readonly DbMaintenanceState _state;
    private readonly MaintenanceLog _log;
    private readonly DbMaintenanceService _service;

    public MaintenanceController(DbMaintenanceState state, MaintenanceLog log, DbMaintenanceService service)
    {
        _state = state; _log = log; _service = service;
    }

    [HttpGet("status")]
    public IActionResult Status()
    {
        var flag = _state.Read();
        return Ok(new
        {
            dbDown = flag.DbDownForMaintenance,
            task = flag.Task,
            reason = flag.Reason,
            since = flag.StartedAt,
            sticky = flag.Sticky,
            running = _service.IsRunning,
            nextScheduledRun = _service.NextScheduledRun == default ? null : _service.NextScheduledRun.ToString("yyyy-MM-ddTHH:mm:ss"),
            lastBackup = _log.LastSuccess("backup"),
            lastMaintenance = _log.LastSuccess("maintenance"),
        });
    }

    [HttpGet("log")]
    public IActionResult Log([FromQuery] int limit = 200) => Ok(_log.Recent(Math.Clamp(limit, 1, 1000)));

    /// <summary>Manual backup. Briefly takes the DB offline (the same flag the nightly job uses).</summary>
    [HttpPost("backup")]
    public async Task<IActionResult> Backup(CancellationToken ct)
    {
        try
        {
            var entry = await _service.RunManualBackupAsync(ct);
            return entry.Status == "success" ? Ok(entry) : StatusCode(500, entry);
        }
        catch (InvalidOperationException ex)
        {
            return Conflict(new { error = ex.Message });
        }
    }

    /// <summary>Clears a sticky flag after a human has inspected/restored the database.</summary>
    [HttpPost("clear-flag")]
    public IActionResult ClearFlag()
    {
        if (_service.IsRunning) return Conflict(new { error = "A task is running; wait for it to finish." });
        _state.Clear();
        return Ok(new { cleared = true });
    }
}
