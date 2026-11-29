using System.Diagnostics;
using System.Text.RegularExpressions;
using Microsoft.AspNetCore.Mvc;

namespace JobSearchAPI.Controllers;

/// <summary>
/// Returns the newest Greenhouse "security code" from Gmail (read-only token) so the
/// application agent can finish forms that email an 8-character confirmation code.
/// Runs SearchCode/greenhouse_code.py, which only reads Greenhouse code emails.
/// </summary>
[ApiController]
[Route("api/[controller]")]
[Tags("GreenhouseCode")]
public class GreenhouseCodeController : ControllerBase
{
    private readonly IConfiguration _config;
    public GreenhouseCodeController(IConfiguration config) { _config = config; }

    [HttpGet]
    public async Task<IActionResult> Get([FromQuery] string company = "", [FromQuery] int minutes = 10)
    {
        if (company.Length > 60 || !Regex.IsMatch(company, @"^[A-Za-z0-9 .&\-]*$"))
            return BadRequest(new { error = "bad company" });
        minutes = Math.Clamp(minutes, 1, 60);

        var searchCode = Path.GetFullPath(Path.Combine(Directory.GetCurrentDirectory(), "..", "..", "SearchCode"));
        var psi = new ProcessStartInfo
        {
            FileName = _config["Python:Executable"] ?? "python",
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            UseShellExecute = false,
            WorkingDirectory = searchCode,
        };
        psi.ArgumentList.Add(Path.Combine(searchCode, "greenhouse_code.py"));
        psi.ArgumentList.Add("--minutes"); psi.ArgumentList.Add(minutes.ToString());
        if (company.Length > 0) { psi.ArgumentList.Add("--company"); psi.ArgumentList.Add(company); }

        try
        {
            using var proc = Process.Start(psi);
            if (proc == null) return StatusCode(500, new { error = "could not start python" });
            var stdout = (await proc.StandardOutput.ReadToEndAsync()).Trim();
            var stderr = (await proc.StandardError.ReadToEndAsync()).Trim();
            await proc.WaitForExitAsync();
            if (proc.ExitCode == 0 && Regex.IsMatch(stdout, "^[A-Za-z0-9]{8}$"))
                return Ok(new { code = stdout, info = stderr });
            return NotFound(new { error = "no recent code email", detail = stderr });
        }
        catch (Exception ex) { return StatusCode(500, new { error = ex.Message }); }
    }
}
