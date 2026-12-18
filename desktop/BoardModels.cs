using System.ComponentModel;
using System.Runtime.CompilerServices;
using Avalonia.Media;
using Avalonia.Media.Imaging;

namespace StrongholdAssistant.Desktop;

public abstract class ObservableState : INotifyPropertyChanged
{
    public event PropertyChangedEventHandler? PropertyChanged;

    protected void Notify([CallerMemberName] string? property = null) =>
        PropertyChanged?.Invoke(this, new PropertyChangedEventArgs(property));

    protected bool Set<T>(ref T field, T value, [CallerMemberName] string? property = null)
    {
        if (EqualityComparer<T>.Default.Equals(field, value))
            return false;
        field = value;
        Notify(property);
        return true;
    }
}

public sealed class OperatorCard : ObservableState
{
    private static readonly string[] RankColors =
        ["#757F91", "#527A68", "#22766E", "#2763B8", "#8661A9", "#9B5E29"];
    private static readonly string[] RankNumbers = ["Ⅰ", "Ⅱ", "Ⅲ", "Ⅳ", "Ⅴ", "Ⅵ"];
    private bool _selected;
    private bool _showName;
    public bool ShowName { get => _showName; internal set => Set(ref _showName, value); }
    private bool _preferred;
    private bool _banned;

    internal OperatorCard(OperatorData data)
    {
        Id = data.Id;
        Name = data.Name;
        Main = data.Main;
        Sub = data.Sub;
        Melee = data.Melee;
        BondLabel = string.Join('、', data.Bonds);
        Tier = data.Tier;
        Range = data.Range;
        Trait = data.Trait;
        EliteTrait = string.IsNullOrWhiteSpace(data.TraitElite) ? data.Trait : data.TraitElite;
        var index = Math.Clamp(Tier - 1, 0, RankColors.Length - 1);
        Rank = RankNumbers[index];
        RankColor = Brush.Parse(RankColors[index]);
        Details = $"{Name} · {Rank} 阶 · {data.Profession}\n{string.Join("、", data.Bonds)}\n{data.Trait}";
        Portrait = ReadIcon(data.Avatar);
    }

    internal static Bitmap? ReadIcon(string path)
    {
        if (!File.Exists(path))
            return null;
        return new Bitmap(path);
    }

    public string Id { get; }
    public string Name { get; }
    public string[] Main { get; }
    public string[] Sub { get; }
    public bool Melee { get; }
    public string BondLabel { get; }
    internal int[][] Range { get; }
    public int Tier { get; }
    public string Rank { get; }
    public IBrush RankColor { get; }
    public string Trait { get; }
    public string EliteTrait { get; }
    public string TraitFor(bool elite) => elite ? EliteTrait : Trait;
    public string Details { get; }
    public Bitmap? Portrait { get; }
    public bool Selected { get => _selected; internal set => Set(ref _selected, value); }
    public bool Preferred { get => _preferred; internal set => Set(ref _preferred, value); }
    public bool Banned { get => _banned; internal set => Set(ref _banned, value); }
}

public sealed class EquipmentCard : ObservableState
{
    private bool _showName;
    public bool ShowName { get => _showName; internal set => Set(ref _showName, value); }
    internal EquipmentCard(EquipmentData data)
    {
        Name = data.Name;
        Tier = data.Tier;
        Icon = OperatorCard.ReadIcon(data.Icon);
        Grant = data.Grant;
        Details = string.IsNullOrEmpty(data.Grant)
            ? $"{Name}\n{data.Effect}" : $"{Name}\n{data.Effect}\n与变形同构体搭配可获得{data.Grant}";
    }

    public string Name { get; }
    public int Tier { get; }
    public string? Grant { get; }
    public string Details { get; }
    public Bitmap? Icon { get; }
    public bool MissingIcon => Icon == null;
}

public sealed record EquipmentGroup(int Tier, EquipmentCard[] Items)
{
    public string Label => $"{Tier} 阶";
}

public sealed record OperatorTierGroup(int Tier, OperatorCard[] Items)
{
    public bool HasTier => Tier > 0;
    public string Label => $"{Tier} 阶";
}

internal sealed record TemplateGhost(OperatorCard Operator, bool Elite, string Direction, bool Valid);

internal sealed record Unit(OperatorCard Operator, bool Elite, string Direction, EquipmentCard[] Equips, int? SalePrice)
{
    internal Guid CopyId { get; init; } = Guid.NewGuid();
    public Unit(OperatorCard op) : this(op, false, "right", [], null) { }
}

public sealed class BoardSlot : ObservableState
{
    private Unit? _unit;
    private bool _targeted;
    private int _jianleiBonus;
    private TemplateGhost? _ghost;
    private bool _showName;
    public bool ShowName { get => _showName; internal set => Set(ref _showName, value); }

    internal BoardSlot(int index, int row, int col, bool bench = false, TileData? tile = null, int columns = 5)
    {
        Index = index;
        Row = row;
        Col = col;
        Bench = bench;
        Label = bench ? $"备战位 {index + 1}" : $"第 {index / columns + 1} 行第 {index % columns + 1} 格";
        Deployable = tile?.Deployable ?? true;
        High = tile?.High ?? false;
        TileName = tile?.Name ?? (bench ? "备战区" : "上阵槽位");
        TileColor = tile == null ? null : Brush.Parse(tile.Color);
        Marker = tile?.Marker ?? "";
    }

    public int Index { get; }
    public int Row { get; }
    public int Col { get; }
    public bool Bench { get; }
    public bool Deployable { get; }
    public bool High { get; }
    public bool Targeted { get => _targeted; internal set => Set(ref _targeted, value); }
    internal int JianleiBonus
    {
        get => _jianleiBonus;
        set
        {
            if (!Set(ref _jianleiBonus, value))
                return;
            Notify(nameof(JianleiBuffed));
            Notify(nameof(JianleiLabel));
        }
    }
    public bool JianleiBuffed => JianleiBonus > 0;
    public string JianleiLabel => $"坚雷 +{JianleiBonus}";
    internal TemplateGhost? Ghost
    {
        get => _ghost;
        set
        {
            if (!Set(ref _ghost, value))
                return;
            Notify(nameof(HasGhost));
            Notify(nameof(GhostOperator));
            Notify(nameof(GhostElite));
            Notify(nameof(GhostFacing));
            Notify(nameof(GhostValid));
        }
    }
    public bool HasGhost => Ghost != null;
    public OperatorCard? GhostOperator => Ghost?.Operator;
    public bool GhostElite => Ghost?.Elite ?? false;
    public bool GhostValid => Ghost?.Valid ?? false;
    public string GhostFacing => Ghost?.Direction switch
    {
        "up" => "↑", "down" => "↓", "left" => "←", "right" => "→", _ => ""
    };
    public string TileName { get; }
    public IBrush? TileColor { get; }
    public string Marker { get; }
    public string Label { get; }
    public string Description => Operator is { } op
        ? $"{Label} · {op.Name}{(HasEquipment ? $" · {EquipmentLabel}" : "")}\n{TraitLabel}"
        : $"{Label} · {TileName}{(HasSummon ? $"\n召唤物建议 · {Summon}" : "")}";
    public OperatorCard? Operator => Unit?.Operator;
    public bool Occupied => Unit != null;
    public bool Empty => Unit == null;
    public bool HasTerrain => TileColor != null;
    private string? _summon;
    public string? Summon
    {
        get => _summon;
        internal set
        {
            if (_summon == value) return;
            _summon = value;
            Notify(nameof(Summon));
            Notify(nameof(HasSummon));
            Notify(nameof(ShowPlus));
            Notify(nameof(Description));
        }
    }
    public bool HasSummon => Summon != null;
    public bool ShowPlus => Empty && Deployable && !HasSummon;
    public bool HasEquipment => Unit is { Equips.Length: > 0 };
    public string EquipmentLabel => Unit is { } unit ? string.Join("、", unit.Equips.Select(item => item.Name)) : "";
    public bool Elite => Unit?.Elite ?? false;
    public string TraitLabel => Operator is { } op
        ? $"{(Elite ? "精锐" : "基础")}特质：{op.TraitFor(Elite)}"
        : "";
    public EquipmentCard? LeftEquipment => Unit is { Equips.Length: > 0 } unit ? unit.Equips[0] : null;
    public EquipmentCard? RightEquipment => Unit is { Equips.Length: > 1 } unit ? unit.Equips[1] : null;
    public string Facing => Unit?.Direction switch
    {
        "up" => "↑", "down" => "↓", "left" => "←", "right" => "→", _ => ""
    };

    public bool HasLeftEquipment => LeftEquipment != null;
    public bool HasRightEquipment => RightEquipment != null;

    internal Unit? Unit
    {
        get => _unit;
        set
        {
            if (!Set(ref _unit, value))
                return;
            Notify(nameof(Operator));
            Notify(nameof(Occupied));
            Notify(nameof(Empty));
            Notify(nameof(Elite));
            Notify(nameof(LeftEquipment));
            Notify(nameof(RightEquipment));
            Notify(nameof(HasLeftEquipment));
            Notify(nameof(HasRightEquipment));
            Notify(nameof(Facing));
            Notify(nameof(Description));
            Notify(nameof(TraitLabel));
            Notify(nameof(ShowPlus));
            Notify(nameof(HasEquipment));
            Notify(nameof(EquipmentLabel));
        }
    }

    internal PlacementData? ToPlacement() => Unit is { } unit
        ? new(unit.Operator.Id, Row, Col, Bench, Index, unit.Elite, unit.Direction, unit.Equips.Select(item => item.Name).ToArray(), unit.SalePrice)
        : null;
}

public sealed record BoardChoice(string Id, string Name)
{
    public override string ToString() => Name;
}

internal sealed record BoardDraft(BoardSlot[] Slots, BoardSlot[] Bench, int Columns, string Reference)
{
    internal static BoardSlot[] CreateBench() =>
        Enumerable.Range(0, 10).Select(index => new BoardSlot(index, -1, -1, bench: true)).ToArray();

    public static BoardDraft CreateSimple() => new(
        Enumerable.Range(0, 10).Select(index => new BoardSlot(index, index / 5, index % 5)).ToArray(),
        CreateBench(), 5, "");

    public static BoardDraft CreateMap(MapData map) => new(
        map.Tiles.Select((tile, index) => new BoardSlot(index, tile.Row, tile.Col, tile: tile, columns: map.Columns)).ToArray(),
        CreateBench(), map.Columns, map.Reference);

    public static BoardDraft CreateUnrestricted(MapData source)
    {
        var gateColumns = source.Tiles.Where(tile => tile.Marker is "红" or "蓝")
            .Select(tile => tile.Col).ToHashSet();
        var tiles = source.Tiles.Select(tile => gateColumns.Contains(tile.Col) ? tile :
            new TileData(tile.Row, tile.Col, "一般地块", "#7FA8D9", false, true, "")).ToArray();
        return CreateMap(new MapData("unrestricted", "无限制站位", source.Columns, tiles, ""));
    }
}

public sealed record StackLine(string Label, string Hint);

public sealed class BondProgress(string name, string kind, int count, int need, string? hint = null)
{
    public string Hint => hint ?? Name;
    public string Name { get; } = name;
    public string Kind { get; } = kind;
    public string CountLabel => $"{count} / {need}";
    public bool Active => count >= need;
}
