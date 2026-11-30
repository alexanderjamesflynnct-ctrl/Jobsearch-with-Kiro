using Microsoft.AspNetCore.Mvc;
using Microsoft.Data.Sqlite;
using JobSearchAPI.Data;

namespace JobSearchAPI.Controllers;

/// <summary>
/// Numbers behind the Analytics page: how many applications, when, where, how long each took and how
/// they turned out. "Applied" means a card that has ever been moved to Applied (first time counts). Cards that were skipped,
/// closed before applying, or failed to submit never count.
/// Days are the user's local days (settings.timezone, default America/New_York).
/// </summary>
[ApiController]
[Route("api/analytics")]
[Tags("Analytics")]
public class AnalyticsController : ControllerBase
{
    private readonly JobSearchDatabase _db;
    public AnalyticsController(JobSearchDatabase db) { _db = db; }

    private sealed class App
    {
        public int KanbanId; public string Company = ""; public string Title = ""; public string Url = "";
        public string Source = ""; public string Track = ""; public string Status = ""; public string Outcome = "";
        public string WorkType = ""; public string Resume = ""; public double? Score; public bool Reached;
        public int Seconds; public DateTime AppliedUtc; public DateTime Local;
    }

    private static string WorkTypeOf(string? isRemote, string? location)
    {
        var r = (isRemote ?? "").ToLowerInvariant();
        var l = (location ?? "").ToLowerInvariant();
        if (r == "remote" || l.Contains("remote")) return "Remote";
        if (r == "hybrid") return "Hybrid";
        return "On-site / unspecified";
    }

    private static List<object> Count(IEnumerable<App> apps, Func<App, string> key, int top = 0)
    {
        var q = apps.GroupBy(key).Select(g => new { name = string.IsNullOrWhiteSpace(g.Key) ? "(none)" : g.Key, count = g.Count() })
                    .OrderByDescending(x => x.count).ThenBy(x => x.name);
        return (top > 0 ? q.Take(top) : q).Cast<object>().ToList();
    }

    /// <summary>
    /// Reporting day for an application's local date: Saturday and Sunday applications count on the preceding Friday.
    /// </summary>
    private static DateTime ReportDay(DateTime local)
    {
        var d = local.Date;
        return d.DayOfWeek == DayOfWeek.Saturday ? d.AddDays(-1) : d.DayOfWeek == DayOfWeek.Sunday ? d.AddDays(-2) : d;
    }

    /// <summary>The weekday before a weekday (Monday -> previous Friday).</summary>
    private static DateTime PrevWeekday(DateTime weekday) => weekday.AddDays(weekday.DayOfWeek == DayOfWeek.Monday ? -3 : -1);

    /// <summary>
    /// Weekday streaks over folded report days. Current: anchored on today's report day if it has an application,
    /// otherwise on the previous weekday. Longest: longest run all-time; ties go to the most recent run.
    /// </summary>
    private static (int current, int longest, DateTime? longestStart, DateTime? longestEnd) BuildStreaks(IEnumerable<DateTime> foldedDays, DateTime today)
    {
        var set = new HashSet<DateTime>(foldedDays);
        var anchor = ReportDay(today);
        var cur = set.Contains(anchor) ? anchor : PrevWeekday(anchor);
        var current = 0;
        while (set.Contains(cur)) { current++; cur = PrevWeekday(cur); }

        var longest = 0; DateTime? lStart = null, lEnd = null;
        DateTime? runStart = null; DateTime prev = default; var len = 0;
        foreach (var day in set.OrderBy(x => x))
        {
            if (runStart != null && PrevWeekday(day) == prev) len++;
            else { runStart = day; len = 1; }
            prev = day;
            if (len >= longest) { longest = len; lStart = runStart; lEnd = day; }
        }
        return (current, longest, lStart, lEnd);
    }

    /// <summary>
    /// Applications per ISO 8601 week (Mon-Sun), all-time. Uses the same applied set and local dates as the rest of the page.
    /// avg_per_week = applications in completed weeks / completed weeks (first application's week up to, not including, the current week; zero weeks included).
    /// </summary>
    private static object BuildWeekly(IReadOnlyCollection<App> overall, DateTime today)
    {
        static DateTime MondayOf(DateTime d) => d.Date.AddDays(-(((int)d.DayOfWeek + 6) % 7));
        static string LabelOf(DateTime monday) =>
            $"{System.Globalization.ISOWeek.GetYear(monday)}-W{System.Globalization.ISOWeek.GetWeekOfYear(monday):00} ({monday.ToString("MMM d", System.Globalization.CultureInfo.InvariantCulture)})";
        static object Row(DateTime monday, int count) => new { label = LabelOf(monday), week_start = monday.ToString("yyyy-MM-dd"), count };

        var thisMonday = MondayOf(today);
        var byWeek = overall.GroupBy(a => MondayOf(a.Local)).ToDictionary(g => g.Key, g => g.Count());
        var firstMonday = overall.Count == 0 ? thisMonday : overall.Min(a => MondayOf(a.Local));
        if (firstMonday > thisMonday) firstMonday = thisMonday;

        var weeks = new List<object>();
        var completedTotal = 0; var completedWeeks = 0;
        for (var m = thisMonday; m >= firstMonday; m = m.AddDays(-7))
        {
            var c = byWeek.TryGetValue(m, out var v) ? v : 0;
            weeks.Add(Row(m, c));
            if (m < thisMonday) { completedTotal += c; completedWeeks++; }
        }
        return new
        {
            current = Row(thisMonday, byWeek.TryGetValue(thisMonday, out var cur) ? cur : 0),
            weeks,
            avg_per_week = completedWeeks == 0 ? 0 : Math.Round(completedTotal / (double)completedWeeks, 1, MidpointRounding.AwayFromZero)
        };
    }

    [HttpGet]
    public async Task<IActionResult> Get([FromQuery] string? company = null, [FromQuery] string? track = null, [FromQuery] int days = 30)
    {
        using var conn = _db.CreateConnection();
        await conn.OpenAsync();

        using var tzCmd = conn.CreateCommand();
        tzCmd.CommandText = "SELECT value FROM settings WHERE key = 'timezone'";
        var tzId = (await tzCmd.ExecuteScalarAsync())?.ToString() ?? "America/New_York";
        TimeZoneInfo tz;
        try { tz = TimeZoneInfo.FindSystemTimeZoneById(tzId); } catch { tz = TimeZoneInfo.Utc; }

        var all = new List<App>();
        using (var cmd = conn.CreateCommand())
        {
            cmd.CommandText = @"
                SELECT k.id, k.status, k.fail_type, k.track, k.match_score, k.resume_version,
                       j.company, j.title, j.url, j.source, j.location, j.is_remote,
                       COALESCE((SELECT MIN(changed_at) FROM kanban_history h WHERE h.kanban_id = k.id AND h.to_status = 'Applied'),
                                (SELECT MIN(changed_at) FROM kanban_history h WHERE h.kanban_id = k.id AND h.to_status = 'Failed'),
                                k.updated_at) AS applied_at,
                       (SELECT COUNT(*) FROM kanban_history h WHERE h.kanban_id = k.id AND h.to_status IN ('Interviewed', 'Accepted Job')) AS reached,
                       (SELECT COALESCE(SUM(duration_seconds), 0) FROM job_timers t WHERE t.kanban_id = k.id) AS secs
                FROM kanban_jobs k
                JOIN job_listings j ON j.id = k.job_listing_id
                WHERE (EXISTS (SELECT 1 FROM kanban_history h WHERE h.kanban_id = k.id AND h.to_status = 'Applied'))   -- only cards that were really moved to Applied; skipped, closed and failed-to-submit cards never count
                  AND (@track IS NULL OR k.track = @track)";
            cmd.Parameters.AddWithValue("@track", string.IsNullOrWhiteSpace(track) ? DBNull.Value : track);
            using var r = await cmd.ExecuteReaderAsync();
            while (await r.ReadAsync())
            {
                string S(int i) => r.IsDBNull(i) ? "" : r.GetString(i);
                if (r.IsDBNull(12)) continue;
                var utc = DateTime.Parse(r.GetString(12), null, System.Globalization.DateTimeStyles.AssumeUniversal | System.Globalization.DateTimeStyles.AdjustToUniversal);
                var status = S(1);
                all.Add(new App
                {
                    KanbanId = r.GetInt32(0), Status = status, Track = S(3),
                    Outcome = status == "Failed" ? (string.IsNullOrWhiteSpace(S(2)) ? "Failed" : S(2)) : status,
                    Score = r.IsDBNull(4) ? null : r.GetDouble(4), Resume = S(5),
                    Company = S(6).Trim(), Title = S(7), Url = S(8), Source = S(9),
                    WorkType = WorkTypeOf(S(11), S(10)), Reached = r.GetInt32(13) > 0,
                    Seconds = Convert.ToInt32(r.GetValue(14)), AppliedUtc = utc,
                    Local = TimeZoneInfo.ConvertTimeFromUtc(utc, tz)
                });
            }
        }

        var today = TimeZoneInfo.ConvertTimeFromUtc(DateTime.UtcNow, tz).Date;

        // The company drop-down: every company applied to, most applications first (not narrowed by the company filter).
        var companyOptions = all.GroupBy(a => a.Company, StringComparer.OrdinalIgnoreCase)
            .Select(g => new { company = g.First().Company, count = g.Count() })
            .OrderByDescending(x => x.count).ThenBy(x => x.company, StringComparer.OrdinalIgnoreCase).ToList();

        IEnumerable<App> scope = all;
        if (!string.IsNullOrWhiteSpace(company))
            scope = scope.Where(a => string.Equals(a.Company, company.Trim(), StringComparison.OrdinalIgnoreCase));
        var overall = scope.ToList();                       // company-filtered, all dates
        var apps = days > 0 ? overall.Where(a => a.Local.Date > today.AddDays(-days)).ToList() : overall;

        int InDays(int n) => overall.Count(a => a.Local.Date > today.AddDays(-n));
        var byDay = overall.GroupBy(a => a.Local.Date).ToDictionary(g => g.Key, g => g.Count());
        // Best days: all-time totals per folded report day (Sat/Sun count on Friday); ties go to the most recent date.
        var foldedDays = overall.GroupBy(a => ReportDay(a.Local))
            .Select(g => new { date = g.Key, count = g.Count(), weekend = g.Count(a => a.Local.Date != g.Key) })
            .OrderByDescending(x => x.count).ThenByDescending(x => x.date).ToList();
        var topDays = foldedDays.Take(10).Select((x, i) => new
        {
            rank = i + 1, date = x.date.ToString("yyyy-MM-dd"),
            weekday = x.date.ToString("ddd", System.Globalization.CultureInfo.InvariantCulture),
            count = x.count, weekend_count = x.weekend
        }).ToList();
        var best = foldedDays.FirstOrDefault();
        // Streaks: weekdays only, weekend applications folded to Friday.
        var (streak, longestDays, longestStart, longestEnd) = BuildStreaks(overall.Select(a => ReportDay(a.Local)), today);

        // Chart: one bar per weekday (Mon-Fri, zero-filled) of folded report days; Saturday/Sunday applications count on the
        // preceding Friday (ReportDay). Window definition: the chart covers report days from the window start (today - (days-1);
        // "all time" = the first report day, capped at 730 days back) through today's report day. A weekend application whose
        // Friday falls before the window start is outside the window, so the chart total can differ from summary.in_window
        // (which counts raw local dates) by exactly those applications.
        var reportToday = ReportDay(today);
        var windowStart = days > 0 ? today.AddDays(-(days - 1)) : (foldedDays.Count == 0 ? reportToday : foldedDays.Min(x => x.date));
        if (windowStart < today.AddDays(-729)) windowStart = today.AddDays(-729);
        var foldedByDay = foldedDays.ToDictionary(x => x.date);
        var perDay = new List<object>();
        for (var dt = windowStart; dt <= reportToday; dt = dt.AddDays(1))
        {
            if (dt.DayOfWeek == DayOfWeek.Saturday || dt.DayOfWeek == DayOfWeek.Sunday) continue;
            foldedByDay.TryGetValue(dt, out var f);
            perDay.Add(new { date = dt.ToString("yyyy-MM-dd"), count = f?.count ?? 0, weekend_count = f?.weekend ?? 0 });
        }

        var timed = apps.Where(a => a.Seconds > 0).Select(a => a.Seconds).OrderBy(s => s).ToList();
        double? median = timed.Count == 0 ? null : (timed.Count % 2 == 1 ? timed[timed.Count / 2] : (timed[timed.Count / 2 - 1] + timed[timed.Count / 2]) / 2.0);

        string Band(App a) => a.Score is null ? "No score" : a.Score >= 80 ? "80+" : a.Score >= 65 ? "65-79" : a.Score >= 50 ? "50-64" : "Under 50";
        var bands = new[] { "80+", "65-79", "50-64", "Under 50", "No score" };
        var scoreBands = bands.Select(b => new
        {
            band = b, count = apps.Count(a => Band(a) == b), reached = apps.Count(a => Band(a) == b && a.Reached)
        }).Where(x => x.count > 0).ToList();

        var weekdays = new[] { "Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun" };
        var byWeekday = weekdays.Select((n, i) => new { name = n, count = apps.Count(a => ((int)a.Local.DayOfWeek + 6) % 7 == i) }).ToList();

        var list = apps.OrderByDescending(a => a.AppliedUtc).Take(500).Select(a => new
        {
            kanban_id = a.KanbanId, applied_at = a.Local.ToString("yyyy-MM-dd HH:mm"), company = a.Company, title = a.Title,
            source = a.Source, outcome = a.Outcome, score = a.Score, url = a.Url, seconds = a.Seconds
        }).ToList();

        return Ok(new
        {
            timezone = tz.Id,
            companies = companyOptions,
            summary = new
            {
                total = overall.Count,
                in_window = apps.Count,
                today = InDays(1), last7 = InDays(7), last30 = InDays(30),
                active_days = byDay.Count,
                avg_per_active_day = byDay.Count == 0 ? 0 : Math.Round(overall.Count / (double)byDay.Count, 1),
                best_day = best == null ? null : new { date = best.date.ToString("yyyy-MM-dd"), count = best.count, weekend_count = best.weekend },
                top_days = topDays,
                streak,
                longest_streak = longestDays == 0 ? null : new { days = longestDays, start = longestStart!.Value.ToString("yyyy-MM-dd"), end = longestEnd!.Value.ToString("yyyy-MM-dd") },
                reached_interview = apps.Count(a => a.Reached),
                distinct_companies = apps.Select(a => a.Company.ToLowerInvariant()).Distinct().Count()
            },
            time = new
            {
                timed_count = timed.Count,
                avg_seconds = timed.Count == 0 ? (double?)null : Math.Round(timed.Average(), 0),
                median_seconds = median,
                total_seconds = timed.Sum()
            },
            per_day = perDay,
            weekly = BuildWeekly(overall, today),
            by_weekday = byWeekday,
            by_source = Count(apps, a => a.Source),
            by_track = Count(apps, a => a.Track),
            by_work_type = Count(apps, a => a.WorkType),
            by_resume = Count(apps, a => a.Resume),
            by_outcome = Count(apps, a => a.Outcome),
            by_score_band = scoreBands,
            top_companies = Count(apps, a => a.Company, 10),
            applications = list
        });
    }
}
