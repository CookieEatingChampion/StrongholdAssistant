namespace StrongholdAssistant.Desktop;

public sealed partial class SimulatorViewModel
{
    private IReadOnlyList<SavedMapTemplate> _savedMapTemplates = [];
    private SavedMapTemplate? _selectedMapTemplate;
    private bool _placingMapTemplate;
    private bool _templateCanApply;
    private string _mapTemplateHint = "";
    private BoardSlot? _templateAnchor;
    private SavedMapTemplateUnit[] _templateUnits = [];

    private sealed record TemplateCandidate(SavedMapTemplateUnit Entry, OperatorCard Operator,
        BoardSlot? DesiredSlot, bool PlaceOnMap);
    private sealed record TemplatePlacementPlan(TemplateCandidate[] Candidates,
        BoardSlot[] FreeBench, string? Failure)
    {
        public bool CanApply => Failure == null;
        public int BenchCount => Candidates.Count(candidate => !candidate.PlaceOnMap);
    }

    private const string MapTemplatePlacementHint =
        "移动鼠标预览 · 单击放置 · Ctrl+R 旋转 90° · Ctrl+F 左右翻转 · Esc/右键取消";

    public IReadOnlyList<SavedMapTemplate> SavedMapTemplates => _savedMapTemplates;
    public SavedMapTemplate? SelectedMapTemplate
    {
        get => _selectedMapTemplate;
        set
        {
            if (!Set(ref _selectedMapTemplate, value))
                return;
            _templateUnits = [];
            Notify(nameof(CanStartMapTemplatePlacement));
            ClearMapTemplatePreview();
        }
    }
    public bool HasMapUnits => IsFullMap && Slots.Any(slot => slot.Occupied);
    public bool CanStartMapTemplatePlacement => IsFullMap && !Loading &&
        !ChoosingFacing && SelectedMapTemplate != null && !IsPlacingMapTemplate;
    public bool IsPlacingMapTemplate => _placingMapTemplate;
    public bool ShowPlacementHint => !HasInspected && !IsPlacingMapTemplate;
    public bool CanPlaceMapTemplate => _templateCanApply;
    public string MapTemplateHint
    {
        get => _mapTemplateHint;
        private set => Set(ref _mapTemplateHint, value);
    }

    internal void LoadSavedMapTemplates()
    {
        try
        {
            _savedMapTemplates = SavedMapTemplateStore.Load();
            Notify(nameof(SavedMapTemplates));
            SelectedMapTemplate = _savedMapTemplates.FirstOrDefault();
        }
        catch (Exception error)
        {
            Notice = $"读取地图模板失败 · {error.Message}";
        }
    }

    internal void SaveMapTemplate(string name)
    {
        if (!HasMapUnits || ChoosingFacing || string.IsNullOrWhiteSpace(name))
            return;
        var occupied = Slots.Where(slot => slot.Unit != null).ToArray();
        var top = occupied.Min(slot => slot.Row);
        var left = occupied.Min(slot => slot.Col);
        var entries = occupied.Select(slot =>
        {
            var unit = slot.Unit!;
            return new SavedMapTemplateUnit(unit.Operator.Id, slot.Row - top, slot.Col - left,
                unit.Direction, unit.Elite);
        }).ToArray();
        var template = new SavedMapTemplate(Guid.NewGuid(), name.Trim(), DateTimeOffset.UtcNow, entries);
        try
        {
            SavedMapTemplateStore.Save(template);
            _savedMapTemplates = [template, .._savedMapTemplates];
            Notify(nameof(SavedMapTemplates));
            SelectedMapTemplate = template;
            Notice = $"已保存地图模板「{template.Name}」";
        }
        catch (Exception error)
        {
            Notice = $"保存地图模板失败 · {error.Message}";
        }
    }

    internal void StartMapTemplatePlacement()
    {
        if (!CanStartMapTemplatePlacement || SelectedMapTemplate is not { } template)
            return;
        if (_selected is { } selected)
            Select(selected);
        ClearMapTemplatePreview();
        _templateUnits = template.Units.ToArray();
        Inspected = null;
        _placingMapTemplate = true;
        Notify(nameof(IsPlacingMapTemplate));
        Notify(nameof(ShowPlacementHint));
        Notify(nameof(CanStartMapTemplatePlacement));
        Notify(nameof(CanUseJianlei));
        MapTemplateHint = MapTemplatePlacementHint;
    }

    internal void ClearMapTemplatePreview()
    {
        _templateAnchor = null;
        _templateCanApply = false;
        foreach (var slot in Slots.Concat(Bench))
            slot.Ghost = null;
        Notify(nameof(CanPlaceMapTemplate));
        if (IsPlacingMapTemplate)
            MapTemplateHint = MapTemplatePlacementHint;
    }

    internal void CancelMapTemplatePlacement()
    {
        if (!IsPlacingMapTemplate)
            return;
        ClearMapTemplatePreview();
        _templateUnits = [];
        _placingMapTemplate = false;
        MapTemplateHint = "";
        Notify(nameof(IsPlacingMapTemplate));
        Notify(nameof(ShowPlacementHint));
        Notify(nameof(CanStartMapTemplatePlacement));
        Notify(nameof(CanUseJianlei));
    }

    /// <summary>放置预览中把模板顺时针旋转 90°，干员朝向同步旋转。</summary>
    internal void RotateMapTemplate()
    {
        if (!IsPlacingMapTemplate || _templateUnits.Length == 0)
            return;
        _templateUnits = NormalizeTemplateUnits(_templateUnits.Select(unit => unit with
        {
            RowOffset = unit.ColOffset,
            ColOffset = -unit.RowOffset,
            Direction = RotateDirection(unit.Direction)
        }));
        RefreshMapTemplatePreview();
    }

    /// <summary>放置预览中把模板左右翻转，干员朝向同步镜像。</summary>
    internal void FlipMapTemplate()
    {
        if (!IsPlacingMapTemplate || _templateUnits.Length == 0)
            return;
        _templateUnits = NormalizeTemplateUnits(_templateUnits.Select(unit => unit with
        {
            ColOffset = -unit.ColOffset,
            Direction = FlipDirection(unit.Direction)
        }));
        RefreshMapTemplatePreview();
    }

    internal void PreviewMapTemplate(BoardSlot anchor)
    {
        if (!IsPlacingMapTemplate || anchor.Bench || SelectedMapTemplate is not { } template ||
            ReferenceEquals(anchor, _templateAnchor))
            return;
        _templateAnchor = anchor;
        foreach (var slot in Slots.Concat(Bench))
            slot.Ghost = null;

        var plan = BuildTemplatePlacement(anchor, template);
        var benchIndex = 0;
        foreach (var candidate in plan.Candidates)
        {
            if (!candidate.PlaceOnMap && benchIndex < plan.FreeBench.Length)
                plan.FreeBench[benchIndex++].Ghost = new TemplateGhost(candidate.Operator,
                    candidate.Entry.Elite, candidate.Entry.Direction, plan.CanApply);
            if (candidate.DesiredSlot is not { } target)
                continue;
            // 重叠时保留真正会上场的干员虚影；其余干员计入备战区。
            if (target.Ghost == null || candidate.PlaceOnMap)
                target.Ghost = new TemplateGhost(candidate.Operator, candidate.Entry.Elite,
                    candidate.Entry.Direction, plan.CanApply && candidate.PlaceOnMap);
        }
        _templateCanApply = plan.CanApply;
        Notify(nameof(CanPlaceMapTemplate));
        MapTemplateHint = plan.Failure ?? (plan.BenchCount == 0
            ? "位置有效，点击放置全部干员"
            : $"可上场 {plan.Candidates.Length - plan.BenchCount} 名，{plan.BenchCount} 名将进入备战区，点击放置");
    }

    internal void PlaceMapTemplate(BoardSlot anchor)
    {
        if (!IsPlacingMapTemplate || anchor.Bench || SelectedMapTemplate is not { } template)
            return;
        var plan = BuildTemplatePlacement(anchor, template);
        if (!plan.CanApply)
        {
            _templateAnchor = null;
            PreviewMapTemplate(anchor);
            Notice = plan.Failure!;
            return;
        }

        // 先完成全部合法性和容量检查，再统一写入，失败时棋盘与备战区都不变。
        var benchIndex = 0;
        foreach (var candidate in plan.Candidates)
        {
            var target = candidate.PlaceOnMap ? candidate.DesiredSlot! : plan.FreeBench[benchIndex++];
            target.Unit = new Unit(candidate.Operator)
            {
                Elite = candidate.Entry.Elite,
                Direction = candidate.Entry.Direction
            };
        }
        CancelMapTemplatePlacement();
        BoardChanged();
        Notice = $"已放置地图模板「{template.Name}」" +
            (plan.BenchCount > 0 ? $"，{plan.BenchCount} 名干员进入备战区" : "");
    }

    private TemplatePlacementPlan BuildTemplatePlacement(BoardSlot anchor, SavedMapTemplate template)
    {
        var units = ActiveTemplateUnits(template);
        if (units.Length == 0)
            return new([], [], "放置失败：模板中没有干员");

        var (originRow, originCol) = TemplateOrigin(anchor, units);
        var cells = Slots.ToDictionary(slot => (slot.Row, slot.Col));
        var claimed = new HashSet<BoardSlot>();
        var candidates = new List<TemplateCandidate>(units.Length);
        string? failure = null;
        foreach (var entry in units)
        {
            var op = FindOperator(entry.OperatorId);
            if (op == null || op.Banned)
            {
                failure ??= $"放置失败：干员不可用：{op?.Name ?? entry.OperatorId}";
                continue;
            }
            cells.TryGetValue((originRow + entry.RowOffset, originCol + entry.ColOffset),
                out var target);
            var placeOnMap = target != null && target.Empty && CanPlace(op, target) &&
                claimed.Add(target);
            candidates.Add(new TemplateCandidate(entry, op, target, placeOnMap));
        }

        var freeBench = Bench.Where(slot => slot.Empty).ToArray();
        var benchCount = candidates.Count(candidate => !candidate.PlaceOnMap);
        if (benchCount > freeBench.Length)
            failure ??= $"放置失败：备战区空位不足（需要 {benchCount}，剩余 {freeBench.Length}）";
        return new(candidates.ToArray(), freeBench, failure);
    }

    private SavedMapTemplateUnit[] ActiveTemplateUnits(SavedMapTemplate template) =>
        _templateUnits.Length > 0 ? _templateUnits : template.Units;

    private void RefreshMapTemplatePreview()
    {
        if (_templateAnchor is not { } anchor)
        {
            ClearMapTemplatePreview();
            return;
        }
        _templateAnchor = null;
        PreviewMapTemplate(anchor);
    }

    private static SavedMapTemplateUnit[] NormalizeTemplateUnits(
        IEnumerable<SavedMapTemplateUnit> units)
    {
        var list = units.ToArray();
        if (list.Length == 0)
            return list;
        var minRow = list.Min(unit => unit.RowOffset);
        var minCol = list.Min(unit => unit.ColOffset);
        return list.Select(unit => unit with
        {
            RowOffset = unit.RowOffset - minRow,
            ColOffset = unit.ColOffset - minCol
        }).ToArray();
    }

    private static string RotateDirection(string direction) => direction switch
    {
        "up" => "right", "right" => "down", "down" => "left", "left" => "up", _ => direction
    };

    private static string FlipDirection(string direction) => direction switch
    {
        "left" => "right", "right" => "left", _ => direction
    };

    /// <summary>模板以包围盒中心对准指针所在格；奇数尺寸取正中格，偶数尺寸取中心偏下一格。</summary>
    private static (int Row, int Col) TemplateOrigin(BoardSlot hovered,
        IReadOnlyList<SavedMapTemplateUnit> units)
    {
        var minRow = units.Min(entry => entry.RowOffset);
        var maxRow = units.Max(entry => entry.RowOffset);
        var minCol = units.Min(entry => entry.ColOffset);
        var maxCol = units.Max(entry => entry.ColOffset);
        return (hovered.Row - (minRow + maxRow + 1) / 2,
                hovered.Col - (minCol + maxCol + 1) / 2);
    }
}
