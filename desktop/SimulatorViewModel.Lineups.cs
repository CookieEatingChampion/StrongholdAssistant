namespace StrongholdAssistant.Desktop;

public sealed partial class SimulatorViewModel
{
    private IReadOnlyList<SavedLineup> _savedLineups = [];
    private SavedLineup? _selectedLineup;

    public IReadOnlyList<SavedLineup> SavedLineups => _savedLineups;

    public SavedLineup? SelectedLineup
    {
        get => _selectedLineup;
        set
        {
            if (Set(ref _selectedLineup, value))
                Notify(nameof(HasSelectedLineup));
        }
    }

    public bool HasSelectedLineup => SelectedLineup != null;

    internal void LoadSavedLineups()
    {
        try
        {
            _savedLineups = SavedLineupStore.Load();
            Notify(nameof(SavedLineups));
            SelectedLineup = _savedLineups.FirstOrDefault();
        }
        catch (Exception error)
        {
            Notice = $"读取阵容库失败 · {error.Message}";
        }
    }

    internal void SaveLineup(string name)
    {
        if (!IsSimple || !HasLineup || string.IsNullOrWhiteSpace(name))
            return;

        var slots = Slots.Concat(Bench).Where(slot => slot.Occupied)
            .Select(slot =>
            {
                var unit = slot.Unit!;
                return new SavedLineupSlot(unit.Operator.Id, slot.Index, slot.Bench, unit.Elite,
                    unit.Equips.Select(item => item.Name).ToArray());
            }).ToArray();
        var lineup = new SavedLineup(Guid.NewGuid(), name.Trim(), DateTimeOffset.UtcNow, slots);
        try
        {
            SavedLineupStore.Save(lineup);
            _savedLineups = [lineup, .._savedLineups];
            Notify(nameof(SavedLineups));
            SelectedLineup = lineup;
            Notice = $"已保存「{lineup.Name}」";
        }
        catch (Exception error)
        {
            Notice = $"保存阵容失败 · {error.Message}";
        }
    }

    internal void ApplySavedLineup()
    {
        if (!IsSimple || Loading || Catalog == null || SelectedLineup is not { } lineup)
            return;

        var placements = new Dictionary<BoardSlot, Unit>();
        var skipped = new HashSet<string>();
        var missingEquipment = new HashSet<string>();
        foreach (var entry in lineup.Slots)
        {
            var slots = entry.Bench ? Bench : Slots;
            if (entry.Index < 0 || entry.Index >= slots.Count)
                continue;

            var op = FindOperator(entry.OperatorId);
            if (op == null || op.Banned)
            {
                skipped.Add(op?.Name ?? entry.OperatorId);
                continue;
            }

            var equipped = new List<EquipmentCard>(2);
            foreach (var name in (entry.Equipment ?? []).Take(2))
            {
                var item = Equipment.FirstOrDefault(card => card.Name == name);
                if (item == null)
                    missingEquipment.Add(name);
                else
                    equipped.Add(item);
            }

            placements[slots[entry.Index]] = new Unit(op, entry.Elite, "right", equipped.ToArray(), null);
        }

        if (placements.Count == 0)
        {
            Notice = skipped.Count == 0 ? "所选阵容没有有效棋位" :
                $"所选阵容没有可用干员 · {string.Join("、", skipped)}";
            return;
        }

        StopFollowing();
        Inspected = null;
        if (_selected is { } selected)
            Select(selected);
        foreach (var slot in Slots.Concat(Bench))
            slot.Unit = placements.GetValueOrDefault(slot);
        BoardChanged();
        var feedback = new List<string> { $"已配置「{lineup.Name}」" };
        if (skipped.Count != 0)
            feedback.Add($"禁用或缺失干员已跳过 · {string.Join("、", skipped)}");
        if (missingEquipment.Count != 0)
            feedback.Add($"缺失装备已跳过 · {string.Join("、", missingEquipment)}");
        Notice = string.Join(" · ", feedback);
    }
}
