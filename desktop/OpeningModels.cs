using System.Text.Json.Serialization;

namespace StrongholdAssistant.Desktop;

public sealed class OpeningChoice(string name, string kind = "") : ObservableState
{
    private bool _checked;
    public string Name { get; } = name;
    public string Kind { get; } = kind;
    public bool Checked { get => _checked; set => Set(ref _checked, value); }
}

internal sealed record Recognition(bool Ok, string Reason, string[] Main, string[] Sub, string? Stage,
    string? BossId, string[] Training, string[] Lines);
internal sealed record BanGroup(string Name, string[] Ids);
internal sealed record OpeningBans(BanGroup[] Groups, string[] Banned, string[] PreferredBanned);
internal sealed record RecommendationContext(string[] BannedBonds, string Boss, string[] Training, string Map, string[]? Excluded = null);
internal sealed record CaptureSize(int Width, int Height, string Actual = "unknown",
    bool Paired = false, string? CaptureNote = null, bool OpeningBlocked = false,
    bool PanelOnly = false, bool ManualClose = false);
internal sealed record CaptureSettings(string Device, bool Tray, string? Font, string? HighlightScope, bool Configured, int FontSize = 15, string PcMethod = "FramePool", bool FastHighlight = false,
    int ShopScale = 100, int ShopOffsetX = 0, int ShopOffsetY = 0);
internal sealed record StartupWarmup(bool Connected, string DeviceError, bool OcrReady, string OcrError);

public sealed record OpeningRecord(string Time, string Screenshot, string Boss, string? Stage,
    [property: JsonPropertyName("banned_main")] string[] Main,
    [property: JsonPropertyName("banned_sub")] string[] Sub,
    [property: JsonPropertyName("boss_id")] string? BossId,
    [property: JsonPropertyName("training_groups")] string[] Training)
{
    public string Label => $"{Time} · {(string.IsNullOrEmpty(Boss) ? Screenshot : Boss)}";
}

public sealed record AvailableGroup(string Name, AvailableOperator[] Operators);

public sealed class AvailableOperator(OperatorCard operatorCard, bool showBonds) : ObservableState
{
    private bool _showBonds = showBonds;
    public OperatorCard Operator { get; } = operatorCard;
    public bool ShowBonds { get => _showBonds; set => Set(ref _showBonds, value); }
}
public sealed record NamedChoice(string Id, string Name)
{
    public override string ToString() => Name;
}
