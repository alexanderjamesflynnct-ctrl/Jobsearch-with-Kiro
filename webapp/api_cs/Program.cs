// <kuria-usings-start>
using kuraiaepiai.Source;
using Microsoft.OpenApi;
using Swashbuckle.AspNetCore.Swagger;
using System.Text.Json;
using System.IO;
using System.Text;
// <kuria-usings-end>
using JobSearchAPI.Data;
using JobSearchAPI.Maintenance;

var builder = WebApplication.CreateBuilder(args);

// ── 1. SERVICES ──────────────────────────────────────────────────────────────

builder.Services.AddControllers(); // This is the most important line for the refactor
builder.Services.AddEndpointsApiExplorer();

// .NET 10 Native OpenAPI 
builder.Services.AddOpenApi();
builder.Services.AddSwaggerGen();

builder.Services.AddCors(options =>
{
    options.AddDefaultPolicy(policy =>
        policy.AllowAnyOrigin()
              .AllowAnyHeader()
              .AllowAnyMethod());
});

// Register our new Database Service
builder.Services.AddSingleton<DbMaintenanceState>();
builder.Services.AddSingleton<MaintenanceLog>();
builder.Services.AddSingleton<JobSearchDatabase>();
builder.Services.AddSingleton<DbMaintenanceService>();
builder.Services.AddHostedService(sp => sp.GetRequiredService<DbMaintenanceService>());

var app = builder.Build();

app.UseSwagger();
app.UseSwaggerUI();

// ── 2. DATABASE INITIALIZATION ───────────────────────────────────────────────

// A non-sticky flag left by a crash mid-maintenance is cleared here, before the schema init.
var recovered = app.Services.GetRequiredService<DbMaintenanceState>().RecoverOnStartup();
if (recovered is not null) Console.WriteLine($"⚠ Cleared stale maintenance flag ({recovered.Task}).");
var db = app.Services.GetRequiredService<JobSearchDatabase>();
db.Initialize();

// ── 3. PIPELINE ──────────────────────────────────────────────────────────────

app.UseCors();

// DB-down gate: while the maintenance flag is set, every /api call except /api/Maintenance gets 503.
app.Use(async (ctx, next) =>
{
    var state = ctx.RequestServices.GetRequiredService<DbMaintenanceState>();
    var path = ctx.Request.Path;
    if (path.StartsWithSegments("/api") && !path.StartsWithSegments("/api/Maintenance")
        && !HttpMethods.IsOptions(ctx.Request.Method))
    {
        var flag = state.Read();
        if (flag.DbDownForMaintenance)
        {
            ctx.Response.StatusCode = 503;
            ctx.Response.Headers["Retry-After"] = "60";
            await ctx.Response.WriteAsJsonAsync(new { error = "DB Down for maintenance", task = flag.Task, reason = flag.Reason, since = flag.StartedAt });
            return;
        }
    }
    try { await next(); }
    catch (DatabaseUnavailableException ex) when (!ctx.Response.HasStarted)
    {
        ctx.Response.StatusCode = 503;
        ctx.Response.Headers["Retry-After"] = "60";
        await ctx.Response.WriteAsJsonAsync(new { error = "DB Down for maintenance", task = ex.Flag.Task, reason = ex.Flag.Reason, since = ex.Flag.StartedAt });
    }
});

if (app.Environment.IsDevelopment())
{
    app.MapOpenApi();
    app.UseSwaggerUI(c =>
    {
        c.SwaggerEndpoint("/openapi/v1.json", "Job Search API v1");
        c.RoutePrefix = "swagger";
    });
}

app.UseHttpsRedirection();

// This replaces all the MapJobsEndpoints, MapKanbanEndpoints, etc.
// It automatically finds all the classes in the /Controllers folder.
app.MapControllers(); 

// Listen URL: Api:Url (config/env, e.g. Api__Url) overrides; default is the usual port 5300.
app.Run(app.Configuration["Api:Url"] is { Length: > 0 } listenUrl ? listenUrl : "http://localhost:5300");