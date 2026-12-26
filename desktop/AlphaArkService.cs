using System.Diagnostics;
using System.Text.Json;

namespace StrongholdAssistant.Desktop;

internal static class AlphaArkService
{
    private static readonly object Gate = new();
    private static readonly HttpClient Client = new(new HttpClientHandler
        { UseProxy = false, AllowAutoRedirect = false })
        { Timeout = TimeSpan.FromSeconds(1), MaxResponseContentBufferSize = 65536 };
    private static Process? owned;
    private static Task<bool>? warming;
    private static bool stopped;

    internal static Task<bool> EnsureAsync()
    {
        lock (Gate)
        {
            if (stopped) return Task.FromResult(false);
            if (warming is { IsCompleted: false }) return warming;
            return warming = Task.Run(StartAsync);
        }
    }

    private static async Task<bool> ReadyAsync()
    {
        try
        {
            using var stats = JsonDocument.Parse(await Client.GetStringAsync("http://127.0.0.1:8850/stats"));
            return stats.RootElement.ValueKind == JsonValueKind.Object &&
                stats.RootElement.TryGetProperty("requests", out _) &&
                stats.RootElement.TryGetProperty("ms_per_request", out _);
        }
        catch (Exception e) when (e is HttpRequestException or TaskCanceledException or JsonException)
        { return false; }
    }

    private static ProcessStartInfo? LaunchInfo()
    {
        var root = GameBridge.ApplicationRoot;
        var script = Path.Combine(root, "tools", "start_alpha_ark.py");
        if (!File.Exists(script)) return null;
        var config = Path.Combine(root, ".tools", "alpha-ark-python.txt");
        var python = Environment.GetEnvironmentVariable("ALPHA_ARK_PYTHON");
        if (string.IsNullOrEmpty(python) && File.Exists(config)) python = File.ReadAllText(config).Trim();
        bool cached = string.IsNullOrEmpty(python);
        if (cached)
        {
            var cache = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "StrongholdAssistant", "AlphaArk");
            if (!Directory.Exists(cache)) return null;
            python = Directory.EnumerateDirectories(cache, "cpu-*").OrderDescending()
                .Select(folder => Path.Combine(folder, "Scripts", "python.exe")).FirstOrDefault(File.Exists);
        }
        if (!File.Exists(python) || !Path.IsPathFullyQualified(python)) return null;
        var start = new ProcessStartInfo(python)
        {
            WorkingDirectory = root, CreateNoWindow = true, UseShellExecute = false,
            RedirectStandardError = true, RedirectStandardOutput = true,
            ArgumentList = { "-X", "utf8", "-B", script, "--desktop", Environment.ProcessId.ToString() }
        };
        if (cached) start.ArgumentList.Add("--cached");
        return start;
    }

    private static async Task<bool> StartAsync()
    {
        try
        {
            if (await ReadyAsync()) return true;
            lock (Gate)
            {
                if (stopped) return false;
                if (owned == null || owned.HasExited)
                {
                    var info = LaunchInfo();
                    if (info == null) return false;
                    owned?.Dispose();
                    owned = Process.Start(info);
                    if (owned == null) return false;
                    _ = GameBridge.ReadDiagnosticsAsync(owned);
                    owned.BeginOutputReadLine();
                }
            }
            var timer = Stopwatch.StartNew();
            while (timer.Elapsed < TimeSpan.FromSeconds(45))
            {
                await Task.Delay(350);
                if (await ReadyAsync()) return true;
                lock (Gate)
                    if (stopped || owned == null || owned.HasExited) return false;
            }
        }
        catch (Exception e) { Trace.WriteLine(e); }
        return false;
    }

    internal static void Stop()
    {
        lock (Gate)
        {
            stopped = true;
            try
            {
                if (owned is { HasExited: false })
                {
                    owned.Kill(entireProcessTree: true);
                }
            }
            catch (Exception e) { Trace.WriteLine(e); }
            finally { owned?.Dispose(); owned = null; }
        }
    }
}
