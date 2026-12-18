namespace StrongholdAssistant.Desktop;

public sealed partial class SimulatorViewModel
{
    public IReadOnlyList<SavedLineup> SavedLineups { get; private set; } = [];
    internal Guid CurrentId { get; private set; } = Guid.NewGuid();
    public SavedLineup? SelectedLineup => SavedLineups.FirstOrDefault(x => x.Id == CurrentId);
    private SavedLineup? _pending;
    private sealed record RestorePoint(BoardChoice Board, Guid Id, Unit?[] Units);
    private RestorePoint? _rollback;

    private void SetIdentity(Guid id)
    {
        CurrentId = id;
        Notify(nameof(SelectedLineup));
    }

    internal void LoadSavedLineups()
    {
        try
        {
            SavedLineups = SavedLineupStore.Load();
            Notify(nameof(SavedLineups));
            Notify(nameof(SelectedLineup));
        }
        catch (Exception error) { Notice = $"读取模板失败 · {error.Message}"; }
    }

    private bool Persist(SavedLineup lineup)
    {
        try { SavedLineupStore.Save(lineup); }
        catch (Exception error) { Notice = $"保存模板失败 · {error.Message}"; return false; }
        SavedLineups = [lineup, ..SavedLineups.Where(x => x.Id != lineup.Id)];
        Notify(nameof(SavedLineups));
        Notify(nameof(SelectedLineup));
        return true;
    }

    private SavedLineup Snapshot()
    {
        if (_pending != null)
        {
            var offsets = _templateUnits.ToDictionary(x => x.CopyId);
            return _pending with { Slots = _pending.Slots.Select(s =>
                offsets.TryGetValue(s.CopyId, out var u) ? s with
                { OffsetRow = u.RowOffset, OffsetCol = u.ColOffset, Direction = u.Direction } : s).ToArray() };
        }
        var field = Slots.Where(s => s.Occupied).ToArray();
        var top = field.Length == 0 ? 0 : field.Min(s => s.Row);
        var left = field.Length == 0 ? 0 : field.Min(s => s.Col);
        var units = field.Concat(Bench.Where(s => s.Occupied)).Select((s,i) =>
        {
            var unit = s.Unit!;
            return new SavedLineupSlot(unit.Operator.Id, s.Bench || IsSimple ? s.Index : i,
                s.Bench, unit.Elite, unit.Equips.Select(e => e.Name).ToArray(), unit.CopyId,
                unit.Direction, unit.SalePrice, s.Bench ? null : s.Row-top, s.Bench ? null : s.Col-left);
        }).ToArray();
        return new(CurrentId, SelectedLineup?.Name ?? "", DateTimeOffset.UtcNow, units);
    }

    internal bool CanSaveRoster => !Loading && !ChoosingFacing && (HasLineup || _pending != null);

    internal bool SaveTemplate(string name)
    {
        if (!CanSaveRoster || string.IsNullOrWhiteSpace(name)) return false;
        var saved = Snapshot() with { Id = SelectedLineup?.Id ?? Guid.NewGuid(),
            Name = name.Trim(), SavedAt = DateTimeOffset.UtcNow };
        if (!Persist(saved)) return false;
        SetIdentity(saved.Id);
        if (_pending != null) _pending = saved;
        StopFollowing();
        Notice = "";
        return true;
    }

    internal bool RenameTemplate(SavedLineup lineup, string name) =>
        !string.IsNullOrWhiteSpace(name) && Persist(lineup with { Name = name.Trim() });

    internal bool CopyTemplate(SavedLineup lineup) =>
        Persist(new(Guid.NewGuid(), lineup.Name + " 副本", DateTimeOffset.UtcNow,
            lineup.Slots.Select(s => s with { CopyId = Guid.NewGuid() }).ToArray()));

    internal bool DeleteTemplate(SavedLineup lineup)
    {
        try { SavedLineupStore.Delete(lineup.Id); }
        catch (Exception error) { Notice = $"删除模板失败 · {error.Message}"; return false; }
        SavedLineups = SavedLineups.Where(x => x.Id != lineup.Id).ToArray();
        Notify(nameof(SavedLineups));
        if (CurrentId == lineup.Id)
        {
            SetIdentity(Guid.NewGuid());
            if (_pending != null) _pending = _pending with { Id = CurrentId };
        }
        return true;
    }

    private static SavedMapTemplate AsMapTemplate(SavedLineup lineup)
    {
        var entries = lineup.Slots.Select(s => new SavedMapTemplateUnit(s.OperatorId,
            s.Bench ? -1 : s.OffsetRow ?? s.Index / 5, s.Bench ? s.Index : s.OffsetCol ?? s.Index % 5,
            s.Direction, s.Elite, s.Equipment, s.SalePrice, s.CopyId)).ToArray();
        return new(lineup.Id, lineup.Name, lineup.SavedAt,
            NormalizeTemplateUnits(entries.Where(x => x.RowOffset >= 0)), entries.Where(x => x.RowOffset < 0).ToArray());
    }

    private Unit RestoreUnit(SavedMapTemplateUnit entry, OperatorCard op) =>
        new(op, entry.Elite, entry.Direction, (entry.Equipment ?? []).Take(2)
            .Select(name => Equipment.FirstOrDefault(e => e.Name == name)).OfType<EquipmentCard>().ToArray(), entry.SalePrice);

    internal void SelectTemplate(SavedLineup lineup)
    {
        if (lineup.Id == CurrentId || Loading) return;
        FinishDeployment(false);
        SwitchRoster(Board, lineup);
    }

    private void SwitchRoster(BoardChoice destination, SavedLineup roster)
    {
        var available = roster.Slots.Where(s => FindOperator(s.OperatorId) is { Banned: false }).ToArray();
        if ((available.Length == 0 && roster.Slots.Length > 0) || (destination.Id == "simple" && available.Length > 20))
        {
            Notify(nameof(SelectedLineup));
            Notify(nameof(Board));
            Notice = available.Length == 0 ? "没有可用干员，已保留当前阵容" : "简易模式容量不足，已保留当前阵容";
            return;
        }
        var previous = _rollback ?? new RestorePoint(Board, CurrentId, Slots.Concat(Bench).Select(s => s.Unit).ToArray());
        EndPlacement();
        StopFollowing();
        ChangeBoard(destination);
        SetIdentity(roster.Id);
        if (IsFullMap && available.Any(x => !x.Bench))
        {
            _rollback = previous;
            _pending = roster with { Slots = available };
            StartMapTemplatePlacement();
        }
        else
        {
            var ordered = available.OrderByDescending(s => s.Bench);
            foreach (var entry in ordered)
            {
                var group = entry.Bench ? Bench : Slots;
                var slot = group.FirstOrDefault(s => s.Index == entry.Index && s.Empty)
                    ?? group.FirstOrDefault(s => s.Empty) ?? Bench.First(s => s.Empty);
                slot.Unit = new Unit(FindOperator(entry.OperatorId)!, entry.Elite, entry.Direction,
                    (entry.Equipment ?? []).Select(n => Equipment.FirstOrDefault(e => e.Name == n))
                        .OfType<EquipmentCard>().Take(2).ToArray(), entry.SalePrice) { CopyId = entry.CopyId };
            }
        }
        BoardChanged();
        if (available.Length < roster.Slots.Length)
            Notice = $"跳过 {roster.Slots.Length - available.Length} 名禁用或缺失干员";
    }

    private void ChangeBoard(BoardChoice destination)
    {
        ClearJianleiTarget();
        Inspected = null;
        if (_selected is { } selected) Select(selected);
        foreach (var slot in Slots.Concat(Bench)) slot.Unit = null;
        Set(ref _board, destination, nameof(Board));
        foreach (var property in new[] { nameof(VisibleTransfers), nameof(ModeButton), nameof(Slots),
                     nameof(Bench), nameof(Columns), nameof(IsSimple), nameof(IsFullMap),
                     nameof(PlacementHint), nameof(HasMapUnits), nameof(CanStartMapTemplatePlacement), nameof(CanUseJianlei) })
            Notify(property);
    }

    internal void CancelMapTemplatePlacement()
    {
        var restore = _rollback;
        EndPlacement();
        if (restore == null) return;
        ChangeBoard(restore.Board);
        SetIdentity(restore.Id);
        foreach (var (slot, unit) in Slots.Concat(Bench).Zip(restore.Units))
            slot.Unit = unit?.Operator.Banned == true ? null : unit;
        BoardChanged();
    }
}
