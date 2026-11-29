using Microsoft.AspNetCore.Mvc;
using Microsoft.OpenApi;
using Swashbuckle.AspNetCore.Swagger;
using System.Text.Json;
using System.Text;
using kuraiaepiai.Source;

namespace kuraiaepiai.Controllers;

[ApiController]
[Route("Kuria")]
[Tags("Kuriāēpīai-Managed")]
public class KuriaController : ControllerBase
{
    private readonly ISwaggerProvider _swaggerProvider;
    public KuriaController(ISwaggerProvider swaggerProvider) => _swaggerProvider = swaggerProvider;

    [HttpGet("push")]
    public async Task<IActionResult> Push()
    {
        try {
            var doc = _swaggerProvider.GetSwagger("v1", null, "/");
            var baseUrl = $"{Request.Scheme}://{Request.Host}";
            doc.Servers = new List<OpenApiServer> { new OpenApiServer { Url = baseUrl } };
            using var sw = new StringWriter();
            var writer = new Microsoft.OpenApi.OpenApiJsonWriter(sw);
            doc.SerializeAsV3(writer);
            string json = sw.ToString();
            await System.IO.File.WriteAllTextAsync("swagger.json", json, Encoding.UTF8);
            var report = await (new KuraiaepiaiReporter()).GenerateReport(Directory.GetCurrentDirectory(), json, baseUrl);
            using var client = new HttpClient();
            var response = await client.PostAsJsonAsync("http://localhost:8000/api/collect", report);
            return response.IsSuccessStatusCode ? Ok("Synced!") : BadRequest("Sync failed.");
        } catch (System.Exception ex) { return Problem(ex.Message); }
    }

    [HttpGet("health")]
    public IActionResult Health() => Ok(new { Status = "Healthy", Timestamp = System.DateTime.UtcNow });
}