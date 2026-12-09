namespace StrongholdAssistant.Desktop;

public sealed partial class SimulatorViewModel
{
    private IReadOnlyList<SavedMapTemplate> _savedMapTemplates = [];
    private SavedMapTemplate? _selectedMapTemplate;
    private bool _placingMapTemplate;
    private bool _templateCanApply;
    private string _mapTemplateHint = "";
    private BoardSlot? _templateAnchor;

    public IReadOnlyList<SavedMapTemplate> SavedMapTemplates => _savedMapTemplates;
    public SavedMapTemplate? SelectedMapTemplate
    {
        get => _selectedMapTemplate;
        set
        {
            if (!Set(ref _selectedMapTemplate, value))
                return;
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
        if (!CanStartMapTemplatePlacement)
            return;
        if (_selected is { } selected)
            Select(selected);
        Inspected = null;
        _placingMapTemplate = true;
        Notify(nameof(IsPlacingMapTemplate));
        Notify(nameof(ShowPlacementHint));
        Notify(nameof(CanStartMapTemplatePlacement));
        Notify(nameof(CanUseJianlei));
        MapTemplateHint = "移动鼠标选择左上角位置，点击地图一键放置 · Esc 或右键取消";
    }

    internal void ClearMapTemplatePreview()
    {
        _templateAnchor = null;
        _templateCanApply = false;
        foreach (var slot in Slots)
            slot.Ghost = null;
        Notify(nameof(CanPlaceMapTemplate));
        if (IsPlacingMapTemplate)
            MapTemplateHint = "移动鼠标选择左上角位置，点击地图一键放置 · Esc 或右键取消";
    }

    internal void CancelMapTemplatePlacement()
    {
        if (!IsPlacingMapTemplate)
            return;
        ClearMapTemplatePreview();
        _placingMapTemplate = false;
        MapTemplateHint = "";
        Notify(nameof(IsPlacingMapTemplate));
        Notify(nameof(ShowPlacementHint));
        Notify(nameof(CanStartMapTemplatePlacement));
        Notify(nameof(CanUseJianlei));
    }

    internal void PreviewMapTemplate(BoardSlot anchor)
    {
        if (!IsPlacingMapTemplate || anchor.Bench || SelectedMapTemplate is not { } template ||
            ReferenceEquals(anchor, _templateAnchor))
            return;
        _templateAnchor = anchor;
        foreach (var slot in Slots)
            slot.Ghost = null;
        var cells = Slots.ToDictionary(slot => (slot.Row, slot.Col));
        var used = new HashSet<BoardSlot>();
        string? reason = null;
        foreach (var entry in template.Units)
        {
            var op = FindOperator(entry.OperatorId);
            if (op == null || op.Banned)
            {
                reason ??= $"干员不可用：{op?.Name ?? entry.OperatorId}";
                continue;
            }
            if (!cells.TryGetValue((anchor.Row + entry.RowOffset, anchor.Col + entry.ColOffset),
                    out var target))
            {
                reason ??= "模板超出地图边界";
                continue;
            }
            var unique = used.Add(target);
            var valid = unique && target.Empty && CanPlace(op, target);
            target.Ghost = new TemplateGhost(op, entry.Elite, entry.Direction, valid);
            if (!valid)
                reason ??= !unique ? "模板位置重叠" : target.Occupied ? "目标位置已有干员" :
                    !target.Deployable ? "目标地块不可部署" : "地面干员不能放在高台";
        }
        _templateCanApply = reason == null && used.Count == template.Units.Length;
        Notify(nameof(CanPlaceMapTemplate));
        MapTemplateHint = _templateCanApply ? "位置有效，点击放置全部干员" : reason ?? "模板无法放置";
    }

    internal void PlaceMapTemplate(BoardSlot anchor)
    {
        if (!IsPlacingMapTemplate || SelectedMapTemplate is not { } template)
            return;
        _templateAnchor = null;
        PreviewMapTemplate(anchor);
        if (!CanPlaceMapTemplate)
        {
            Notice = MapTemplateHint;
            return;
        }
        var cells = Slots.ToDictionary(slot => (slot.Row, slot.Col));
        foreach (var entry in template.Units)
        {
            var target = cells[(anchor.Row + entry.RowOffset, anchor.Col + entry.ColOffset)];
            var op = FindOperator(entry.OperatorId)!;
            target.Unit = new Unit(op) { Elite = entry.Elite, Direction = entry.Direction };
        }
        CancelMapTemplatePlacement();
        BoardChanged();
        Notice = $"已放置地图模板「{template.Name}」";
    }
}
