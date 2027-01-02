using System.Diagnostics;
using System.Text;
using System.Text.Json;

namespace StrongholdAssistant.Desktop;

internal sealed record OperatorData(string Id, string Name, int Tier, string[] Bonds, string Avatar,
    string[] Main, string[] Sub, bool Melee, string Profession, string Trait, int[][] Range,
    string? TraitElite = null, string[]? GainBonds = null);
internal sealed record BondDefinition(string Name, string Kind, int Need, bool Bannable);
internal sealed record EquipmentData(string Name, int Tier, string Effect, string Icon, string? Grant);
internal sealed record TileData(int Row, int Col, string Name, string Color, bool High, bool Deployable, string Marker);
internal sealed record MapData(string Id, string Name, int Columns, TileData[] Tiles, string Reference);
internal sealed record BossData(string Id, string Name);
internal sealed record TrainingData(string Name, string[] Enemies);
internal sealed record GameCatalog(OperatorData[] Operators, BondDefinition[] Bonds, MapData[] Maps,
    EquipmentData[] Equipment, string[] Preferred, BossData[] Bosses, TrainingData[] Training);
internal sealed record PlacementData(string CharId, int Row, int Col, bool Bench, int Slot,
    bool Elite, string Direction, string[] Equips, int? SalePrice);
internal sealed record BoardEvaluation(Dictionary<string, int> Counts, Dictionary<string, int> Totals, string[] Details,
    string[]? Pending = null, Dictionary<string, string[]>? ByBond = null);
internal sealed record RoundContext(int Turn = 5, int Life = 18, int Level = 5, int Investor = 0, int Other = 0);
internal sealed record SquadBuffData(int Row, int Col, int Rounds);

internal static partial class GameBridge
{
    private static readonly JsonSerializerOptions JsonOptions = new(JsonSerializerDefaults.Web);
    private static readonly SemaphoreSlim PreferenceLock = new(1);
    public static event Action<string>? Diagnostic;

    public static Task<GameCatalog> LoadCatalogAsync() =>
        RunAsync<GameCatalog>(new { action = "catalog" });

    public static Task<BoardEvaluation> EvaluateAsync(bool full, PlacementData[] units, SquadBuffData? squadBuff, RoundContext context) =>
        RunAsync<BoardEvaluation>(new { action = "evaluate", full, units, squadBuff, context });

    public static async Task<string[]> SetPreferencesAsync(string[] ids)
    {
        await PreferenceLock.WaitAsync();
        try
        {
            return await RunAsync<string[]>(new { action = "preferences", ids });
        }
        finally
        {
            PreferenceLock.Release();
        }
    }

    public static async Task<string[]> SetPreferredAsync(string charId, bool preferred)
    {
        await PreferenceLock.WaitAsync();
        try
        {
            return await RunAsync<string[]>(new { action = "preference", charId, preferred });
        }
        finally
        {
            PreferenceLock.Release();
        }
    }

    internal static string FindProject()
    {
        for (var path = new DirectoryInfo(AppContext.BaseDirectory); path != null; path = path.Parent)
        {
            if (File.Exists(Path.Combine(path.FullName, "desktop", "game_bridge.py")) &&
                File.Exists(Path.Combine(path.FullName, "assets", "data", "operators.json")))
                return path.FullName;
        }

        throw new InvalidOperationException("找不到项目数据，请从 StrongholdAssistant 源码目录启动。");
    }

    private static string PackagedWorker => Path.Combine(AppContext.BaseDirectory, "backend", "StrongholdWorker.exe");
    internal static string ApplicationRoot => File.Exists(PackagedWorker) ? AppContext.BaseDirectory : FindProject();
    internal static string ConfigDirectory => Path.GetFullPath(
        Environment.GetEnvironmentVariable("STRONGHOLD_CONFIG_DIR") is { Length: > 0 } configured
            ? configured : Path.Combine(ApplicationRoot, "config"));

    internal static string? AlphaRoot { get; set; }
    internal static string AlphaLabel { get; set; } = "未加载模型";
    private static (string? Root,string Label)? match;
    internal static string MatchLabel => match?.Label ?? AlphaLabel;
    internal static bool Pinned => match.HasValue;
    internal static void PinAlpha() => match ??= (AlphaRoot,AlphaLabel);
    internal static void EndAlpha() => match=null;

    internal static ProcessStartInfo Worker(params string[] args)
    {
        var packed = PackagedWorker;
        var root = ApplicationRoot;
        var python = Path.Combine(root, ".venv", "Scripts", "python.exe");
        if (!File.Exists(packed) && !File.Exists(python))
            throw new InvalidOperationException("找不到 .venv 下的 Python 环境。");

        var start = new ProcessStartInfo(File.Exists(packed) ? packed : python)
        {
            WorkingDirectory = root,
            CreateNoWindow = true,
            UseShellExecute = false,
            RedirectStandardInput = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            StandardInputEncoding = new UTF8Encoding(false),
            StandardOutputEncoding = Encoding.UTF8,
            StandardErrorEncoding = Encoding.UTF8
        };

        var active=match.HasValue?match.Value.Root:AlphaRoot;
        if (!string.IsNullOrWhiteSpace(active))
            start.Environment["STRONGHOLD_ALPHA_ROOT"] = active;
        else if (!start.Environment.ContainsKey("STRONGHOLD_ALPHA_ROOT"))
            start.Environment["STRONGHOLD_ALPHA_ROOT"] = root;
        start.Environment["PYTHONIOENCODING"] = "utf-8";
        start.Environment["STRONGHOLD_CONFIG_DIR"] = ConfigDirectory;
        if (!File.Exists(packed))
        {
            start.ArgumentList.Add("-B");
            start.ArgumentList.Add(Path.Combine(root, "desktop", "game_bridge.py"));
        }
        foreach (var arg in args)
            start.ArgumentList.Add(arg);
        return start;
    }

    internal static async Task<T> RunAsync<T>(object request, int seconds = 15, CancellationToken cancel = default, bool coachService=false)
    {
        if(coachService) return await CoachCall<T>(request,seconds,cancel);
        using var process = Process.Start(Worker()) ??
            throw new InvalidOperationException("无法启动游戏数据服务。");
        var stdout = process.StandardOutput.ReadToEndAsync();
        var stderr = ReadDiagnosticsAsync(process);
        try
        {
            await process.StandardInput.WriteAsync(JsonSerializer.Serialize(request, JsonOptions));
            process.StandardInput.Close();
            await process.WaitForExitAsync(cancel).WaitAsync(TimeSpan.FromSeconds(seconds));
        }
        catch (OperationCanceledException)
        {
            if (!process.HasExited)
                process.Kill(entireProcessTree: true);
            throw;
        }
        catch (TimeoutException)
        {
            if (!process.HasExited)
                process.Kill(entireProcessTree: true);
            throw new TimeoutException("读取游戏数据超时。");
        }

        if (process.ExitCode != 0)
        {
            var error = await stderr;
            throw new InvalidOperationException(error ?? "游戏数据服务执行失败。");
        }

        await stderr;
        return JsonSerializer.Deserialize<T>(await stdout, JsonOptions) ??
            throw new InvalidOperationException("游戏数据服务返回空结果。");
    }

    internal static async Task<string?> ReadDiagnosticsAsync(Process process)
    {
        const string prefix = "[Stronghold] ";
        string? lastError = null;
        while (await process.StandardError.ReadLineAsync() is { } line)
        {
            if (line.StartsWith(prefix, StringComparison.Ordinal))
                Diagnostic?.Invoke(line[prefix.Length..]);
            else if (!string.IsNullOrWhiteSpace(line) &&
                     !(line.StartsWith("[PYI-", StringComparison.Ordinal) &&
                       line.Contains("due to unhandled exception", StringComparison.Ordinal)))
            {
                lastError = line.Trim();
                Diagnostic?.Invoke(lastError);
            }
        }
        return lastError;
    }
}
