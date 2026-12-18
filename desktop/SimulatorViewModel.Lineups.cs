namespace StrongholdAssistant.Desktop;

public sealed partial class SimulatorViewModel
{
    private IReadOnlyList<SavedLineup> _savedLineups = [];
    private SavedLineup? _selectedLineup;
    private SavedLineup? _bound;
    private Dictionary<BoardSlot, Unit?>? _beforeAuto;
    public IReadOnlyList<SavedLineup> SavedLineups => _savedLineups;
    public SavedLineup? SelectedLineup
    {
        get => _selectedLineup;
        set
        {
            if (!Set(ref _selectedLineup, value)) return;
            CancelMapTemplatePlacement();
            Notify(nameof(HasSelectedLineup));
            Notify(nameof(CanStartMapTemplatePlacement));
        }
    }
    public bool HasSelectedLineup => SelectedLineup != null;
    public bool IsLinked => _bound != null;
    public string ActiveTemplate => _bound == null ? "在设置中应用或管理模板" : $"{_bound.Name} · {_bound.ShortId}";
    public string LinkHint => _bound == null ? "应用模板后切换地图自动布阵" : $"正在跟随 {_bound.Label} · 点击停止跟随";
    private void Bind(SavedLineup? lineup)
    {
        _bound = lineup;
        Notify(nameof(IsLinked));
        Notify(nameof(LinkHint));
        Notify(nameof(ActiveTemplate));
    }

    internal void LoadSavedLineups()
    {
        try
        {
            var id = SelectedLineup?.Id;
            _savedLineups = SavedLineupStore.Load();
            Notify(nameof(SavedLineups));
            SelectedLineup = _savedLineups.FirstOrDefault(x => x.Id == id) ?? _savedLineups.FirstOrDefault();
            if (_bound != null) Bind(_savedLineups.FirstOrDefault(x => x.Id == _bound.Id));
        }
        catch (Exception error) { Notice = $"读取模板失败 · {error.Message}"; }
    }

    private bool Persist(SavedLineup lineup, bool activate)
    {
        try { SavedLineupStore.Save(lineup); }
        catch (Exception error) { Notice = $"保存模板失败 · {error.Message}"; return false; }
        _savedLineups = [lineup, .._savedLineups.Where(x => x.Id != lineup.Id)];
        Notify(nameof(SavedLineups));
        SelectedLineup = lineup;
        if (activate || _bound?.Id == lineup.Id) Bind(lineup);
        return true;
    }

    internal bool SaveTemplate(string name, SavedLineup? update = null)
    {
        if (Loading || !HasLineup || ChoosingFacing || IsPlacingMapTemplate || string.IsNullOrWhiteSpace(name)) return false;
        var occupied = Slots.Concat(Bench).Where(s => s.Occupied).ToArray();
        var slots = new List<SavedLineupSlot>();
        var positions = new List<SavedPosition>();
        var fieldIndex = 0;
        foreach (var slot in occupied)
        {
            var unit = slot.Unit!;
            var index = slot.Bench || IsSimple ? slot.Index : fieldIndex++;
            slots.Add(new(unit.Operator.Id, index, slot.Bench, unit.Elite,
                unit.Equips.Select(e => e.Name).ToArray(), unit.CopyId, unit.Direction, unit.SalePrice));
            positions.Add(new(unit.CopyId, slot.Bench ? -1 : slot.Row,
                slot.Bench ? slot.Index : slot.Col, unit.Direction));
        }
        // 副本 ID 随干员移动，换位、装备和同名干员不会串到别的地图。
        var ids = slots.ToDictionary(s => s.CopyId, s => s.CopyId);
        // 从独立草稿更新时，之前的副本不一定还在。优先匹配相同装备和精锐状态。
        var old = (update?.Slots ?? []).Where(s => !ids.ContainsKey(s.CopyId)).ToList();
        foreach (var added in slots.Where(s => update?.Slots.Any(x => x.CopyId == s.CopyId) != true))
        {
            var previous = old.Where(s => s.OperatorId == added.OperatorId)
                .OrderByDescending(s => (s.Equipment ?? []).SequenceEqual(added.Equipment))
                .ThenByDescending(s => s.Elite == added.Elite)
                .ThenByDescending(s => s.Bench == added.Bench).FirstOrDefault();
            if (previous == null) continue;
            ids[previous.CopyId] = added.CopyId;
            old.Remove(previous);
        }
        var maps = (update?.Maps ?? []).Where(m => m.Key != Board.Id)
            .ToDictionary(m => m.Key, m => m.Value.Where(p => ids.ContainsKey(p.CopyId))
                .Select(p => p with { CopyId = ids[p.CopyId] }).ToArray());
        maps[Board.Id] = positions.ToArray();
        var saved = new SavedLineup(update?.Id ?? Guid.NewGuid(), name.Trim(), DateTimeOffset.UtcNow, slots.ToArray(), maps);
        if (!Persist(saved, true)) return false;
        StopFollowing();
        return true;
    }

    internal bool RenameTemplate(SavedLineup lineup, string name) =>
        !string.IsNullOrWhiteSpace(name) && Persist(lineup with { Name = name.Trim() }, false);

    internal bool DeleteTemplate(SavedLineup lineup)
    {
        try { SavedLineupStore.Delete(lineup.Id); }
        catch (Exception error) { Notice = $"删除模板失败 · {error.Message}"; return false; }
        if (_bound?.Id == lineup.Id) StopTemplateFollow();
        _savedLineups = _savedLineups.Where(x => x.Id != lineup.Id).ToArray();
        Notify(nameof(SavedLineups));
        SelectedLineup = _savedLineups.FirstOrDefault();
        return true;
    }

    private static SavedPosition[] Layout(SavedLineup lineup, string board)
    {
        if (lineup.Maps?.TryGetValue(board, out var exact) == true) return exact;
        if (board == "simple") return [];
        return lineup.Maps?.LastOrDefault(m => m.Key != "simple" && m.Value.Length > 0).Value ?? [];
    }

    private SavedMapTemplate AsMapTemplate(SavedLineup lineup)
    {
        var layout = Layout(lineup, Board.Id).ToDictionary(p => p.CopyId);
        var field = new List<SavedMapTemplateUnit>();
        var reserve = new List<SavedMapTemplateUnit>();
        foreach (var s in lineup.Slots)
        {
            var pos = layout.GetValueOrDefault(s.CopyId);
            var bench = pos != null ? pos.Row < 0 : s.Bench;
            var entry = new SavedMapTemplateUnit(s.OperatorId, bench ? -1 : pos?.Row ?? s.Index / 5,
                pos?.Col ?? (bench ? s.Index : s.Index % 5), pos?.Direction ?? s.Direction, s.Elite, s.Equipment, s.SalePrice, s.CopyId);
            (bench ? reserve : field).Add(entry);
        }
        return new(lineup.Id, lineup.Name, lineup.SavedAt, NormalizeTemplateUnits(field), reserve.ToArray());
    }

    private Unit RestoreUnit(SavedMapTemplateUnit entry, OperatorCard op) =>
        new(op, entry.Elite, entry.Direction, (entry.Equipment ?? []).Take(2)
            .Select(name => Equipment.FirstOrDefault(e => e.Name == name)).OfType<EquipmentCard>().ToArray(), entry.SalePrice);

    private void RestoreIndependentBoard()
    {
        if (_beforeAuto == null) return;
        foreach (var (slot, unit) in _beforeAuto)
            slot.Unit = unit?.Operator.Banned == true ? null : unit;
        _beforeAuto = null;
    }

    internal void StopTemplateFollow()
    {
        Bind(null);
        if (_beforeAuto == null) return;
        CancelMapTemplatePlacement();
        FinishDeployment(false);
        ClearJianleiTarget();
        Inspected = null;
        RestoreIndependentBoard();
        BoardChanged();
    }

    internal void ApplySavedLineup()
    {
        if (Loading || ChoosingFacing || SelectedLineup is not { } lineup) return;
        CancelMapTemplatePlacement();
        if (PlaceLineup(lineup, false)) Bind(lineup);
    }

    private bool PlaceLineup(SavedLineup lineup, bool automatic)
    {
        var layout = Layout(lineup, Board.Id).ToDictionary(p => p.CopyId);
        var pending = new List<(Unit Unit, int R, int C, bool Bench)>();
        var skipped = new List<string>();
        foreach (var s in lineup.Slots.OrderByDescending(s => layout.ContainsKey(s.CopyId)))
        {
            var op = FindOperator(s.OperatorId);
            if (op == null || op.Banned) { skipped.Add(op?.Name ?? s.OperatorId); continue; }
            var pos = layout.GetValueOrDefault(s.CopyId);
            bool reserve = pos != null ? pos.Row < 0 : s.Bench;
            var entry = new SavedMapTemplateUnit(s.OperatorId, 0, 0, pos?.Direction ?? s.Direction, s.Elite, s.Equipment, s.SalePrice);
            var unit = RestoreUnit(entry, op) with { CopyId = s.CopyId };
            if (unit.Equips.Length != (s.Equipment?.Length ?? 0)) skipped.Add(op.Name + "的缺失装备");
            int row = pos?.Row ?? s.Index / 5 + (IsSimple ? 0 : 2);
            int col = pos?.Col ?? (reserve ? s.Index : s.Index % 5 + (IsSimple ? 0 : 4));
            pending.Add((unit, row, col, reserve));
        }
        if (pending.Count == 0 || pending.Count > Slots.Count + Bench.Count)
        {
            Notice = "模板无可用干员或容量不足，已保留原棋盘";
            return false;
        }
        var placements = new Dictionary<BoardSlot, Unit>();
        var field = pending.Where(x => !x.Bench).OrderByDescending(x => x.Unit.Operator.Melee).ToArray();
        var byCell = Slots.ToDictionary(s => (s.Row,s.Col));
        var shift = (Row: 0, Col: 0);
        if (IsFullMap && field.Length > 0 && lineup.Maps?.ContainsKey(Board.Id) != true)
        {
            // 枚举整组平移，优先保留最多合法落点，再尽量靠近原位置。
            shift = (from x in field from s in Slots select (Row:s.Row-x.R, Col:s.Col-x.C)).Distinct()
                .OrderByDescending(d => field.Count(x => byCell.TryGetValue((x.R+d.Row,x.C+d.Col), out var t)
                    && CanPlace(x.Unit.Operator, t)))
                .ThenBy(d => Math.Abs(d.Row) + Math.Abs(d.Col)).First();
        }
        var overflow = new List<Unit>();
        var missing = new List<(Unit Unit, int R, int C)>();
        foreach (var x in field)
        {
            var r = x.R + shift.Row;
            var c = x.C + shift.Col;
            if (!byCell.TryGetValue((r,c), out var target) || !CanPlace(x.Unit.Operator,target) ||
                !placements.TryAdd(target,x.Unit)) missing.Add((x.Unit,r,c));
        }
        foreach (var (unit,r,c) in missing)
        {
            var target = Slots.Where(s => !placements.ContainsKey(s) && CanPlace(unit.Operator,s))
                .OrderBy(s => Math.Abs(s.Row-r)+Math.Abs(s.Col-c)).FirstOrDefault();
            if (target != null) placements[target] = unit;
            else overflow.Add(unit);
        }
        foreach (var x in pending.Where(x => x.Bench))
        {
            if (x.C < 0 || x.C >= Bench.Count || !placements.TryAdd(Bench[x.C], x.Unit)) overflow.Add(x.Unit);
        }
        var free = Bench.Where(s => !placements.ContainsKey(s)).ToArray();
        if (overflow.Count > free.Length)
        {
            Notice = "备战席不足，已保留原棋盘";
            return false;
        }
        for (int i = 0; i < overflow.Count; i++) placements[free[i]] = overflow[i];
        if (automatic && _beforeAuto == null)
            _beforeAuto = Slots.Concat(Bench).ToDictionary(s => s, s => s.Unit);
        StopFollowing();
        ClearJianleiTarget();
        Inspected = null;
        if (_selected is { } selected) Select(selected);
        foreach (var slot in Slots.Concat(Bench)) slot.Unit = placements.GetValueOrDefault(slot);
        BoardChanged();
        if (skipped.Count > 0) Notice = "已跳过禁用或缺失项 · " + string.Join("、", skipped);
        return true;
    }
}
