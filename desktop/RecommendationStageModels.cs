using Avalonia.Media.Imaging;

namespace StrongholdAssistant.Desktop;

public sealed record RecommendationUnitData(string Name, int Tier, int Skill, int Elite, bool Core,
    string[] Equipment, string Note);

public sealed record RecommendationStageData(string Name, int StartRound, int EndRound, int Level,
    string Note, string GearNote, RecommendationUnitData[] Units);

public sealed record RecommendationUnitView(RecommendationUnitData Data, OperatorCard? Operator)
{
    private static readonly string[] Ranks = ["", "Ⅰ", "Ⅱ", "Ⅲ", "Ⅳ", "Ⅴ", "Ⅵ"];
    public EquipmentCard[] Gear { get; init; } = [];
    public string Name => Data.Name;
    public string Badge => Data.Elite > 0 ? $"精{Data.Elite}" : "";
    public string SkillBadge => Data.Skill > 0 ? $"S{Data.Skill}" : "";
    public Avalonia.Media.IBrush TierBrush => Operator?.RankColor ?? Avalonia.Media.Brushes.SlateGray;
    public Bitmap? Portrait => Operator?.Portrait;
    public bool HasPortrait => Portrait != null;
    public string PortraitFallback => Name.Length > 0 ? Name[..1] : "?";
    public string Rank => Data.Tier is >= 1 and <= 6 ? Ranks[Data.Tier] : "";
    public string Skill => Data.Skill > 0 ? $"{Data.Skill}技能" : "";
    public bool HasSkill => Data.Skill > 0;
    public string Elite => Data.Elite > 0 ? $"精锐{Data.Elite}" : "";
    public bool HasElite => Data.Elite > 0;
    public bool Core => Data.Core;
    public string Equipment => string.Join("、", Data.Equipment ?? []);
    public bool HasEquipment => Data.Equipment is { Length: > 0 };
    public string Details => string.Join(" · ", new[] { Name, Rank.Length > 0 ? Rank + "阶" : "", Skill, Elite, Equipment, Data.Note }
        .Where(text => !string.IsNullOrWhiteSpace(text)));
}

public sealed record RecommendationStageView(string Name, string RoundLabel, string Note,
    string GearNote, RecommendationUnitView[] Units, RecommendationUnitView[] Bench)
{
    public bool HasBench => Bench.Length > 0;
    public bool HasGuide => HasNote || HasGearNote;
    public bool HasNote => !string.IsNullOrWhiteSpace(Note);
    public bool HasGearNote => !string.IsNullOrWhiteSpace(GearNote);
}
