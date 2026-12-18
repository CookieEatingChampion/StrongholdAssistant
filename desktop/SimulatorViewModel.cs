using Avalonia.Media.Imaging;

namespace StrongholdAssistant.Desktop;

public sealed partial class SimulatorViewModel : ObservableState, IDisposable
{
    private readonly SemaphoreSlim _bondWorker = new(1);
    private readonly Dictionary<string, BoardDraft> _drafts = new() { ["simple"] = BoardDraft.CreateSimple() };
    private OperatorCard[] _operators = [];
    private BondDefinition[] _bonds = [];
    private IReadOnlyList<OperatorCard> _visible = [];
    private IReadOnlyList<BondProgress> _mainBonds = [];
    private IReadOnlyList<BondProgress> _subBonds = [];
    private string _search = "";
    private string _error = "";
    private string _notice = "";
    private bool _loading = true;
    private bool _calculating;
    private bool _disposed;
    private int _revision;
    private OperatorCard? _selected;
    private BoardSlot? _inspected;
    private BoardChoice _board = new("simple", "简易模式");
    private string _tierFilter = "全部阶数";
    private string _mainFilter = "全部主盟约";
    private string _subFilter = "全部副盟约";
    private bool _onlyPreferred;
    private bool _hideBanned;
    private string _stackSummary = "";
    private string _stackDetails = "";
    private Bitmap? _mapImage;
    private string? _lastMap = "unrestricted";
    internal GameCatalog? Catalog { get; private set; }

    public IReadOnlyList<BoardChoice> Boards { get; private set; } = [new("simple", "简易模式")];
    public IReadOnlyList<BoardChoice> FullMaps => Boards.Where(choice => choice.Id != "simple").ToArray();
    public IReadOnlyList<EquipmentCard> Equipment { get; private set; } = [];
    public IReadOnlyList<string> TierChoices { get; } =
        ["全部阶数", "1 阶", "2 阶", "3 阶", "4 阶", "5 阶", "6 阶"];
    public IReadOnlyList<string> MainChoices { get; private set; } = ["全部主盟约"];
    public IReadOnlyList<string> SubChoices { get; private set; } = ["全部副盟约"];
    public IReadOnlyList<OperatorCard> VisibleOperators => _visible;
    public IReadOnlyList<OperatorTierGroup> VisibleOperatorGroups { get; private set; } = [];
    public IReadOnlyList<BondProgress> MainBonds => _mainBonds;
    public IReadOnlyList<BondProgress> SubBonds => _subBonds;
    public IReadOnlyList<BoardSlot> Slots => _drafts[Board.Id].Slots;
    public IReadOnlyList<BoardSlot> Bench => _drafts[Board.Id].Bench;
    public int Columns => _drafts[Board.Id].Columns;
    public bool IsSimple => Board.Id == "simple";
    public bool IsFullMap => !IsSimple;
    public string ModeButton => IsSimple ? "完整地图" : "简易模式";
    public void ToggleMode()
    {
        if (!IsSimple)
            Board = Boards[0];
        else if ((Boards.FirstOrDefault(choice => choice.Id == _lastMap) ??
                  Boards.Skip(1).FirstOrDefault()) is { } map)
            Board = map;
    }
    public bool HasMapImage => !string.IsNullOrEmpty(_drafts[Board.Id].Reference);
    public Bitmap? MapImage => _mapImage;
    public string BoardCount => $"上场 {Slots.Count(slot => slot.Occupied)} · 备战 {Bench.Count(slot => slot.Occupied)}";
    public string PoolCount => $"{VisibleOperators.Count} 名";
    public string ActiveCount => $"{MainBonds.Concat(SubBonds).Count(bond => bond.Active)} 项已激活";
    public bool HasLineup => Slots.Concat(Bench).Any(slot => slot.Occupied);
    public bool ShowNoResults => !_loading && Error.Length == 0 && VisibleOperators.Count == 0;
    public bool CanRetryCatalog => !_loading && _operators.Length == 0 && Error.Length > 0;
    public bool ShowBondGroups => MainBonds.Count + SubBonds.Count > 0;
    public bool ShowUpdating => _calculating;
    public bool ShowBondPlaceholder => !_calculating && !ShowBondGroups;
    public bool HasError => Error.Length > 0;
    public bool Loading => _loading;
    public string StackSummary => _stackSummary;
    public string StackDetails => _stackDetails;
    public string Notice
    {
        get => _notice;
        private set
        {
            if (Set(ref _notice, value))
                Notify(nameof(HasNotice));
        }
    }
    public bool HasNotice => Notice.Length != 0;
    public BoardSlot? Inspected
    {
        get => _inspected;
        private set
        {
            if (Set(ref _inspected, value))
            {
                Notify(nameof(HasInspected));
                Notify(nameof(ShowPlacementHint));
                Notify(nameof(CanEditInspected));
                Notify(nameof(CanEditFullPlacement));
                PreviewRange();
            }
        }
    }
    public bool HasInspected => Inspected != null;
    public bool CanEditFullPlacement => IsFullMap && Inspected is { Bench: false };

    public BoardChoice Board
    {
        get => _board;
        set
        {
            if (value == null || !_drafts.ContainsKey(value.Id) || value == _board)
                return;
            FinishDeployment(false);
            CancelMapTemplatePlacement();
            ClearJianleiTarget();
            StopFollowing();
            RestoreIndependentBoard();
            Set(ref _board, value);
            Notify(nameof(VisibleTransfers));
            if (value.Id != "simple")
                _lastMap = value.Id;
            Notify(nameof(ModeButton));
            _mapImage?.Dispose();
            _mapImage = null;
            Inspected = null;
            foreach (var property in new[] { nameof(Slots), nameof(Bench), nameof(Columns),
                         nameof(IsSimple), nameof(IsFullMap), nameof(HasMapImage),
                         nameof(MapImage), nameof(PlacementHint), nameof(HasMapUnits),
                         nameof(CanStartMapTemplatePlacement), nameof(CanUseJianlei) })
                Notify(property);
            if (_bound == null) BoardChanged();
            else if (!PlaceLineup(_bound, true))
            {
                var warning = Notice;
                BoardChanged();
                Notice = warning;
            }
        }
    }
    public string Error
    {
        get => _error;
        private set
        {
            if (!Set(ref _error, value))
                return;
            Notify(nameof(HasError));
            Notify(nameof(ShowNoResults));
            Notify(nameof(CanRetryCatalog));
        }
    }
    public string Search
    {
        get => _search;
        set { if (Set(ref _search, value ?? "")) FilterPool(); }
    }
    public string TierFilter
    {
        get => _tierFilter;
        set { if (value != null && Set(ref _tierFilter, value)) FilterPool(); }
    }
    public string MainFilter
    {
        get => _mainFilter;
        set { if (value != null && Set(ref _mainFilter, value)) FilterPool(); }
    }
    public string SubFilter
    {
        get => _subFilter;
        set { if (value != null && Set(ref _subFilter, value)) FilterPool(); }
    }
    public bool OnlyPreferred
    {
        get => _onlyPreferred;
        set { if (Set(ref _onlyPreferred, value)) FilterPool(); }
    }
    public bool HideBanned
    {
        get => _hideBanned;
        set { if (Set(ref _hideBanned, value)) FilterPool(); }
    }

    public string PlacementHint => _selected is { } op
        ? $"已选 {op.Name}，点击棋位上场"
        : IsSimple ? "双击干员上场 · 拖放换位 · 右键编辑" : "拖入干员后选朝向 · 右键编辑";

    public async Task LoadAsync()
    {
        _loading = true;
        Notify(nameof(Loading));
        Notify(nameof(CanRetryCatalog));
        Error = "";
        try
        {
            var catalog = await GameBridge.LoadCatalogAsync();
            if (_disposed)
                return;
            Catalog = catalog;
            var preferred = catalog.Preferred.ToHashSet();
            _operators = catalog.Operators.OrderBy(data => data.Tier)
                .ThenBy(data => data.Name, StringComparer.Ordinal)
                .Select(data => new OperatorCard(data)
                {
                    Preferred = preferred.Contains(data.Id),
                    ShowName = ShowOperatorNames
                }).ToArray();
            _bonds = catalog.Bonds;
            foreach (var map in catalog.Maps)
                _drafts[map.Id] = BoardDraft.CreateMap(map);
            if (catalog.Maps.FirstOrDefault(map => map.Id == "act3autochess_m01") is { } firstMap)
                _drafts["unrestricted"] = BoardDraft.CreateUnrestricted(firstMap);
            Boards = [Boards[0],
                ..(_drafts.ContainsKey("unrestricted")
                    ? new[] { new BoardChoice("unrestricted", "无限制站位") } : []),
                ..catalog.Maps.Select(map => new BoardChoice(map.Id, map.Name))];
            Equipment = catalog.Equipment.Select(item => new EquipmentCard(item) { ShowName = ShowEquipmentNames }).ToArray();
            EquipmentGroups = Equipment.GroupBy(item => item.Tier).OrderBy(group => group.Key)
                .Select(group => new EquipmentGroup(group.Key, group.ToArray())).ToArray();
            Notify(nameof(EquipmentGroups));
            Notify(nameof(VisibleTransfers));
            foreach (var draft in _drafts.Values)
                foreach (var slot in draft.Slots.Concat(draft.Bench))
                    slot.ShowName = ShowOperatorNames;
            MainChoices = [MainChoices[0], .._bonds.Where(b => b.Kind == "主盟约").Select(b => b.Name)];
            SubChoices = [SubChoices[0], .._bonds.Where(b => b.Kind == "副盟约").Select(b => b.Name)];
            foreach (var property in new[] { nameof(Boards), nameof(FullMaps), nameof(Equipment), nameof(MainChoices), nameof(SubChoices) })
                Notify(property);
            FilterPool();
        }
        catch (Exception error)
        {
            if (!_disposed)
                Error = error.Message;
        }
        finally
        {
            _loading = false;
            Notify(nameof(Loading));
            Notify(nameof(CanStartMapTemplatePlacement));
            Notify(nameof(CanUseJianlei));
            Notify(nameof(ShowNoResults));
            Notify(nameof(CanRetryCatalog));
        }
    }

    public void Select(OperatorCard card)
    {
        var next = ReferenceEquals(_selected, card) || card.Banned ? null : card;
        if (_selected is { } previous)
            previous.Selected = false;
        _selected = next;
        if (_selected is { } current)
            current.Selected = true;
        Notify(nameof(PlacementHint));
    }

    public void Inspect(BoardSlot slot)
    {
        if (slot.Occupied)
            Inspected = slot;
    }

    public void PlaceSelected(BoardSlot slot)
    {
        if (_selected is { } card)
            BeginDeployment(card, slot);
        else
            Inspect(slot);
    }

    public void QuickDeploy(OperatorCard card)
    {
        if (!IsSimple || card.Banned)
            return;
        var empty = Slots.FirstOrDefault(slot => slot.Empty);
        if (empty != null)
            Place(card, empty);
        else
            Notice = "上场位已满";
    }

    public bool CanPlace(OperatorCard card, BoardSlot slot) =>
        !card.Banned && slot.Deployable && !(slot.High && card.Melee) &&
        (!slot.Bench || slot.Empty);

    public void Place(OperatorCard card, BoardSlot slot)
    {
        if (!CanPlace(card, slot))
            return;
        slot.Unit = new Unit(card);
        Inspected = slot;
        BoardChanged();
    }

    public bool CanMove(BoardSlot source, BoardSlot target)
    {
        if (source.Operator is not { } op || source == target || !target.Deployable ||
            (target.High && op.Melee) || op.Banned)
            return false;
        return target.Operator is not { } other ||
            (source.Deployable && !(source.High && other.Melee) && !other.Banned);
    }

    public void Move(BoardSlot source, BoardSlot target)
    {
        if (!CanMove(source, target))
            return;
        (source.Unit, target.Unit) = (target.Unit, source.Unit);
        TransferJianlei(source, target);
        Inspected = target;
        BoardChanged();
    }

    public void Remove(BoardSlot slot)
    {
        if (ChoosingFacing || slot.Empty)
            return;
        slot.Unit = null;
        if (Inspected == slot)
            Inspected = null;
        BoardChanged();
    }

    public bool CanEquip(BoardSlot slot) => !ChoosingFacing && !slot.Bench && slot.Occupied;

    public void Equip(EquipmentCard equipment, BoardSlot slot, int? replaceIndex = null)
    {
        if (!CanEquip(slot) || slot.Unit is not { } unit)
            return;

        EquipmentCard[] equips;
        if (replaceIndex is int index)
        {
            if (index < 0 || index >= unit.Equips.Length)
                return;
            equips = (EquipmentCard[])unit.Equips.Clone();
            equips[index] = equipment;
        }
        else
        {
            if (unit.Equips.Length >= 2)
                return;
            equips = [..unit.Equips, equipment];
        }
        slot.Unit = unit with { Equips = equips };
        Inspect(slot);
        BoardChanged();
    }

    public void Unequip(BoardSlot slot)
    {
        if (slot.Unit is not { Equips.Length: > 0 } unit)
            return;
        slot.Unit = unit with { Equips = PairOf(unit) != null ? [] : unit.Equips[..^1] };
        BoardChanged();
    }

    public void ToggleElite(BoardSlot slot)
    {
        if (slot.Unit is not { } unit)
            return;
        slot.Unit = unit with { Elite = !unit.Elite };
        BoardChanged();
    }

    public void SetLineupElite(bool elite)
    {
        if (ChoosingFacing)
            return;
        var changed = false;
        foreach (var slot in Slots.Concat(Bench))
        {
            if (slot.Unit is not { } unit || unit.Elite == elite)
                continue;
            slot.Unit = unit with { Elite = elite };
            changed = true;
        }
        if (changed)
            BoardChanged();
    }

    public void Face(BoardSlot slot, string direction)
    {
        if (slot.Unit is not { } unit || slot.Bench || IsSimple)
            return;
        slot.Unit = unit with { Direction = direction };
        BoardChanged();
    }

    public void SetSalePrice(BoardSlot slot, int? salePrice)
    {
        if (slot.Unit is not { } unit || slot.Bench || IsSimple)
            return;
        slot.Unit = unit with { SalePrice = salePrice };
        BoardChanged();
    }

    public void Clear()
    {
        Bind(null);
        _beforeAuto = null;
        StopFollowing();
        FinishDeployment(false);
        CancelMapTemplatePlacement();
        ClearJianleiTarget();
        foreach (var slot in Slots.Concat(Bench))
            slot.Unit = null;
        Inspected = null;
        if (_selected is { } selected)
            Select(selected);
        BoardChanged();
    }

    public void FilterBond(BondProgress bond)
    {
        var main = bond.Kind == "主盟约" && MainFilter != bond.Name ? bond.Name : MainChoices[0];
        var sub = bond.Kind == "副盟约" && SubFilter != bond.Name ? bond.Name : SubChoices[0];
        var mainChanged = Set(ref _mainFilter, main, nameof(MainFilter));
        var subChanged = Set(ref _subFilter, sub, nameof(SubFilter));
        if (mainChanged || subChanged)
            FilterPool();
    }

    public async Task TogglePreferredAsync(OperatorCard card)
    {
        try
        {
            var preferred = await GameBridge.SetPreferredAsync(card.Id, !card.Preferred);
            foreach (var op in _operators)
                op.Preferred = preferred.Contains(op.Id);
            FilterPool();
            TargetOperatorsChanged?.Invoke();
        }
        catch (Exception error)
        {
            Error = error.Message;
        }
    }

    private void PreviewRange()
    {
        var targets = new HashSet<(int Row, int Col)>();
        if (IsFullMap && Inspected is { Bench: false, Unit: { } unit } slot)
        {
            foreach (var cell in unit.Operator.Range)
            {
                var (row, col) = unit.Direction switch
                {
                    "down" => (cell[1], -cell[0]), "up" => (-cell[1], cell[0]),
                    "left" => (-cell[0], -cell[1]), _ => (cell[0], cell[1])
                };
                targets.Add((slot.Row + row, slot.Col + col));
            }
        }
        foreach (var cell in Slots)
            cell.Targeted = targets.Contains((cell.Row, cell.Col));
    }

    public string ShopStatus
    {
        get => _shopStatus;
        set => Set(ref _shopStatus, value);
    }
    private string _shopStatus = "";
    public event Action? TargetOperatorsChanged;
    public string[] HighlightTargets(string scope)
    {
        var units = Slots.Concat(Bench).Select(slot => slot.Unit).OfType<Unit>().ToArray();
        var lineup = units.Select(unit => unit.Operator).ToHashSet();
        var gear = units.SelectMany(unit => unit.Equips).Select(eq => "equip:" + eq.Name).Distinct();
        return _operators.Where(op => scope switch
        {
            "lineup" => lineup.Contains(op),
            "preferred" => op.Preferred,
            _ => op.Preferred || lineup.Contains(op)
        }).Select(op => op.Id).Concat(gear).ToArray();
    }
    public OperatorCard? FindOperator(string id) => _operators.FirstOrDefault(op => op.Id == id);

    public void ApplyPreferences(IEnumerable<string> ids)
    {
        var selected = ids.ToHashSet(StringComparer.Ordinal);
        foreach (var op in _operators)
            op.Preferred = selected.Contains(op.Id);
        TargetOperatorsChanged?.Invoke();
    }

    public void ApplyOpening(IReadOnlySet<string> bannedIds, string? map)
    {
        FinishDeployment(false);
        bool bansChanged = _operators.Any(op => op.Banned != bannedIds.Contains(op.Id));
        foreach (var op in _operators)
            op.Banned = bannedIds.Contains(op.Id);
        var removed = 0;
        foreach (var slot in _drafts.Values.SelectMany(draft => draft.Slots.Concat(draft.Bench)))
        {
            if (slot.Operator?.Banned != true)
                continue;
            slot.Unit = null;
            removed++;
        }
        if (_selected?.Banned == true)
            Select(_selected);
        if (Inspected?.Empty == true)
            Inspected = null;
        if (Boards.FirstOrDefault(item => item.Id == map && item.Id != "simple") is { } choice)
        {
            _lastMap = choice.Id;
            if (!IsSimple)
                Board = choice;
        }
        FilterPool();
        if (bansChanged && _following is { } card && IsSimple)
        {
            _stageIndex = -1;
            if (ApplyStage(card, false)) return;
        }
        BoardChanged();
        Notice = bannedIds.Count == 0 ? "" : $"本局禁用 {bannedIds.Count} 名干员" +
            (removed > 0 ? $"，已移除 {removed} 个禁用单位" : "");
    }

    public void LoadMapImage()
    {
        if (_mapImage != null || !HasMapImage)
            return;
        _mapImage = new Bitmap(_drafts[Board.Id].Reference);
        Notify(nameof(MapImage));
    }

    private void FilterPool()
    {
        var term = Search.Trim();
        var tier = TierChoices.ToList().IndexOf(TierFilter);
        _visible = _operators.Where(op => op.Name.Contains(term, StringComparison.OrdinalIgnoreCase) &&
            (tier <= 0 || op.Tier == tier) &&
            (MainFilter == MainChoices[0] || op.Main.Contains(MainFilter)) &&
            (SubFilter == SubChoices[0] || op.Sub.Contains(SubFilter)) &&
            (!OnlyPreferred || op.Preferred) && (!HideBanned || !op.Banned)).ToArray();
        var filtered = term.Length > 0 || tier > 0 || OnlyPreferred ||
                       MainFilter != MainChoices[0] || SubFilter != SubChoices[0];
        VisibleOperatorGroups = filtered
            ? (_visible.Count == 0 ? [] : [new OperatorTierGroup(0, _visible.ToArray())])
            : _visible.GroupBy(op => op.Tier)
            .OrderBy(group => group.Key)
            .Select(group => new OperatorTierGroup(group.Key, group.ToArray())).ToArray();
        Notify(nameof(VisibleOperators));
        Notify(nameof(VisibleOperatorGroups));
        Notify(nameof(PoolCount));
        Notify(nameof(ShowNoResults));
    }

    private void BoardChanged()
    {
        foreach (var slot in Slots) slot.Summon = null;
        Notice = "";
        EnsureJianleiTarget();
        PreviewRange();
        Notify(nameof(BoardCount));
        Notify(nameof(HasLineup));
        Notify(nameof(HasMapUnits));
        TargetOperatorsChanged?.Invoke();
        _ = UpdateBondsAsync(++_revision);
    }

    private async Task UpdateBondsAsync(int revision)
    {
        if (!HasLineup)
        {
            UpdateResults(new BoardEvaluation([], [], []));
            SetCalculating(false);
            return;
        }

        var units = Slots.Concat(Bench).Select(slot => slot.ToPlacement()).OfType<PlacementData>().ToArray();
        var full = IsFullMap;
        var squadBuff = full && _jianleiTarget is { Unit: not null } target
            ? new SquadBuffData(target.Row, target.Col, JianleiRounds) : null;
        SetCalculating(true);
        await _bondWorker.WaitAsync();
        try
        {
            if (_disposed || revision != _revision)
                return;
            var result = await GameBridge.EvaluateAsync(full, units, squadBuff, Conditions);
            if (!_disposed && revision == _revision)
                UpdateResults(result);
        }
        catch (Exception error)
        {
            if (!_disposed && revision == _revision)
                Error = error.Message;
        }
        finally
        {
            _bondWorker.Release();
            if (!_disposed && revision == _revision)
                SetCalculating(false);
        }
    }

    internal static string FormatStack(BoardEvaluation result)
    {
        var summary = result.Totals.Count == 0 ? "暂无确定的叠层" :
            string.Join(" · ", result.Totals.Select(pair => $"{pair.Key} +{pair.Value}"));
        return string.Join("\n", new[] { summary }.Concat(result.Pending ?? []));
    }

    private static string Explain(BoardEvaluation result, string name) =>
        result.ByBond?.GetValueOrDefault(name) is { Length: > 0 } lines
            ? string.Join("\n", lines) : $"{name} · 暂无确定的叠层";

    public IReadOnlyList<BondProgress> OrderedBonds => ProgressFor(LastEvaluation);
    public IReadOnlyList<StackLine> StackLines => LinesFor(LastEvaluation);

    internal static StackLine[] LinesFor(BoardEvaluation result)
    {
        var rows = result.Totals.Select(pair => new StackLine($"{pair.Key} +{pair.Value}", Explain(result, pair.Key)))
            .Concat((result.Pending ?? []).Select(text => new StackLine(text, text))).ToArray();
        return rows.Length > 0 ? rows : [new StackLine("暂无确定的叠层", "本回合尚无可确定的叠层事件")];
    }

    internal BondProgress[] ProgressFor(BoardEvaluation result) =>
        _bonds.Where(bond => result.Counts.ContainsKey(bond.Name))
            .Select(bond => new BondProgress(bond.Name, bond.Kind, result.Counts[bond.Name], bond.Need, Explain(result, bond.Name)))
            .OrderByDescending(b => b.Active).ThenByDescending(b => b.Kind == "主盟约").ToArray();

    internal BoardEvaluation LastEvaluation { get; private set; } = new([], [], []);

    private void UpdateResults(BoardEvaluation result)
    {
        LastEvaluation = result;
        var progress = ProgressFor(result);
        _mainBonds = progress.Where(bond => bond.Kind == "主盟约").ToArray();
        _subBonds = progress.Where(bond => bond.Kind == "副盟约").ToArray();
        _stackSummary = FormatStack(result);
        var pending = result.Pending ?? [];
        _stackDetails = string.Join("\n", result.Details.Concat(pending));
        foreach (var property in new[] { nameof(MainBonds), nameof(SubBonds), nameof(ActiveCount), nameof(OrderedBonds), nameof(StackLines),
                     nameof(ShowBondGroups), nameof(ShowBondPlaceholder), nameof(StackSummary), nameof(StackDetails) })
            Notify(property);
    }

    private void SetCalculating(bool value)
    {
        _calculating = value;
        Notify(nameof(ShowUpdating));
        Notify(nameof(ShowBondPlaceholder));
    }

    public void Dispose()
    {
        _disposed = true;
        _mapImage?.Dispose();
        foreach (var op in _operators)
            op.Portrait?.Dispose();
        foreach (var item in Equipment)
            item.Icon?.Dispose();
    }
}
