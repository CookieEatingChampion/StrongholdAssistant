namespace StrongholdAssistant.Desktop;

internal sealed record AlphaMove(int FromRow, int FromCol, int Row, int Col, string Direction, string? Transfer);
internal sealed record AlphaSummon(int Row, int Col, string Name, string Owner);
internal sealed record AlphaResponse(AlphaMove[] Moves, AlphaSummon[] Summons, int SummonTotal, string? Error,
    int? Score, int? Bound, bool Optimal, string? Method, int Trials, double Elapsed, double Rating, int? PriorityScore,
    double Estimate, double Fight, int Candidates, int? Total, string? BattleHint, string? BattleNote, AlphaResponse? Alternative);
internal sealed record SearchOptions(string Mode, int Seconds, string? Target, bool Locked, BoardSlot? Pin, bool Reassign,
    string? Priority, string Wave, bool CompareModel);
internal sealed record AlphaLayout(int Revision, string Stage, int Cap, AlphaResponse Result, BoardDraft Preview,
    Dictionary<string, int> Inventory, BoardEvaluation Evaluation, bool Reassign, AlphaLayout? Alternative = null);

public sealed class TransferOption(EquipmentCard orb, EquipmentCard item, string heading) : ObservableState
{
    public EquipmentCard Orb { get; } = orb;
    public EquipmentCard Item { get; } = item;
    public string Heading { get; } = heading;
    public bool HasHeading => Heading.Length > 0;
    private int _count;
    public int Count
    {
        get => _count;
        set { if (Set(ref _count, Math.Clamp(value, 0, 99))) Notify(nameof(Total)); }
    }
    public int Included { get; private set; }
    public int Total => Count + Included;
    internal void Include(int n)
    {
        Included = n;
        Notify(nameof(Total));
    }
}

public sealed partial class SimulatorViewModel
{
    internal DiagnosticSample? PlacementSample { get; private set; }
    internal RoundContext Conditions { get; private set; } = new();

    internal void SetConditions(RoundContext next)
    {
        var previous = Conditions;
        if (next == previous) return;
        Conditions = next;
        if (next.Level != previous.Level || next.Investor != previous.Investor)
            _ = UpdateBondsAsync(++_revision);
    }

    private readonly Dictionary<string, TransferOption[]> _transferOptions = new();
    public TransferOption[] TransferOptions
    {
        get
        {
            if (_transferOptions.TryGetValue(Board.Id, out var options)) return options;
            var orb = Equipment.Single(e => e.Name == "变形同构体");
            var rows = new List<TransferOption>();
            foreach (var kind in new[] { "主盟约", "副盟约" })
            {
                var heading = kind;
                foreach (var bond in _bonds.Where(b => b.Kind == kind))
                foreach (var item in Equipment.Where(e => e.Grant == bond.Name))
                {
                    rows.Add(new TransferOption(orb, item, heading));
                    heading = "";
                }
            }
            return _transferOptions[Board.Id] = rows.ToArray();
        }
    }

    public TransferOption[] VisibleTransfers => Equipment.Count == 0 ? [] :
        TransferOptions.Where(t => t.Item.Grant != "维多利亚" || t.Item.Name == "维式重锤").ToArray();

    internal void RefreshTransfers()
    {
        // 同一盟约的不同锤子合并显示，实际分配仍保留各道具名称。
        var stock = Inventory(true);
        foreach (var row in VisibleTransfers)
            row.Include(TransferOptions.Where(t => t.Item.Grant == row.Item.Grant)
                .Sum(t => stock.GetValueOrDefault(t.Item.Name)) - row.Count);
    }

    public void EquipTransfer(TransferOption pair, BoardSlot slot)
    {
        if (!CanEquip(slot) || slot.Unit is not { } unit) return;
        if (unit.Operator.Main.Concat(unit.Operator.Sub).Contains(pair.Item.Grant))
        {
            Notice = $"已拥有{pair.Item.Grant}盟约";
            return;
        }
        if (PairOf(unit) == null && unit.Equips.Any(e => e != pair.Orb && e != pair.Item))
        {
            Notice = "请先卸下其他装备";
            return;
        }
        slot.Unit = unit with { Equips = [pair.Orb, pair.Item] };
        Inspect(slot);
        BoardChanged();
    }

    private static EquipmentCard? PairOf(Unit? unit) =>
        unit?.Equips is { Length: 2 } items && items.Any(e => e.Name == "变形同构体")
            ? items.FirstOrDefault(e => !string.IsNullOrEmpty(e.Grant)) : null;

    private Dictionary<string, int> Inventory(bool reassign)
    {
        var stock = TransferOptions.Where(t => t.Count > 0).ToDictionary(t => t.Item.Name, t => t.Count);
        if (reassign)
            foreach (var slot in Slots.Concat(Bench))
                if (PairOf(slot.Unit) is { } item)
                    stock[item.Name] = stock.GetValueOrDefault(item.Name) + 1;
        return stock;
    }

    private Dictionary<BoardSlot, (BoardSlot Source, Unit Unit)> ResolveMoves(
        int revision, string stage, int cap, AlphaResponse result, Dictionary<string, int> inventory, bool reassign)
    {
        if (_disposed || stage != Board.Id || revision != _revision || ChoosingFacing || IsPlacingMapTemplate)
            throw new InvalidOperationException("棋盘状态已变化，请重新生成站位。");

        Unit Strip(Unit unit) => reassign && PairOf(unit) != null ? unit with { Equips = [] } : unit;
        var cells = Slots.ToDictionary(s => (s.Row, s.Col));
        var moves = result.Moves;
        var origins = Slots.Concat(Bench).ToDictionary(s => s.Bench ? (-1, s.Index) : (s.Row, s.Col));
        var sources = new HashSet<BoardSlot>();
        var layout = new Dictionary<BoardSlot, (BoardSlot Source, Unit Unit)>();
        if (moves.Length == 0 || moves.Length > cap)
            throw new InvalidOperationException("方案与上场人数不符。");

        var remaining = new Dictionary<string, int>(inventory);
        foreach (var move in moves)
        {
            if (!origins.TryGetValue((move.FromRow, move.FromCol), out var source) ||
                source.Unit is not { } unit || !sources.Add(source) ||
                !cells.TryGetValue((move.Row, move.Col), out var target) ||
                !CanPlace(unit.Operator, target) || layout.ContainsKey(target) ||
                move.Direction is not ("up" or "down" or "left" or "right"))
                throw new InvalidOperationException("方案包含冲突或不可部署的位置。");
            unit = Strip(unit);
            if (move.Transfer is { } name)
            {
                var pair = TransferOptions.SingleOrDefault(t => t.Item.Name == name);
                if (pair == null || unit.Equips.Length != 0 || remaining.GetValueOrDefault(name) <= 0 ||
                    unit.Operator.Main.Concat(unit.Operator.Sub).Contains(pair.Item.Grant))
                    throw new InvalidOperationException("转职组合与装备或库存冲突，请重新生成。");
                remaining[name]--;
                unit = unit with { Equips = [pair.Orb, pair.Item] };
            }
            layout[target] = (source, unit with { Direction = move.Direction });
        }
        var marked = new HashSet<BoardSlot>();
        foreach (var marker in result.Summons)
            if (!cells.TryGetValue((marker.Row, marker.Col), out var cell) || !cell.Deployable ||
                layout.ContainsKey(cell) || !marked.Add(cell))
                throw new InvalidOperationException("召唤物位置冲突，请重新生成。");

        // 留在备战席的副本保留原槽位，换下的干员再填入空槽。
        foreach (var slot in Bench.Where(s => s.Occupied && !sources.Contains(s)))
            layout[slot] = (slot, Strip(slot.Unit!));
        var free = new Queue<BoardSlot>(Bench.Where(s => !layout.ContainsKey(s)));
        foreach (var slot in Slots.Where(s => s.Occupied && !sources.Contains(s)))
        {
            if (!free.TryDequeue(out var target))
                throw new InvalidOperationException("备战席不足，无法保留全部干员。");
            layout[target] = (slot, Strip(slot.Unit!));
        }
        return layout;
    }

    internal async Task<AlphaLayout> GeneratePlacementAsync(bool personnel, bool summons, SearchOptions search, CancellationToken cancel)
    {
        var stage = Board.Id;
        var context = Conditions;
        var revision = _revision;
        var map = Catalog?.Maps.FirstOrDefault(m => m.Id == stage)
            ?? throw new InvalidOperationException("请先选择具体地图。");
        if (ChoosingFacing || IsPlacingMapTemplate)
            throw new InvalidOperationException("请先完成当前的部署操作。");
        var units = Slots.Concat(Bench).Where(s => s.Occupied)
            .Select(s => search.Reassign && PairOf(s.Unit) != null
                ? s.ToPlacement()! with { Equips = [] } : s.ToPlacement()!).ToArray();
        var cap = personnel ? 9 : 8;
        var transfers = Inventory(search.Reassign);
        var squadBuff = _jianleiTarget is { } buff ? new SquadBuffData(buff.Row, buff.Col, JianleiRounds) : null;
        var input = new
            {
                action = "alphaPlacement", context, stage, units, personnel, summons, transfers, squadBuff,
                search.Mode, search.Seconds, search.Target, search.Locked, search.Priority, search.Wave, search.CompareModel,
                pin = search.Pin is { } pinned ? new { pinned.Row, pinned.Col } : null
            };
        AlphaResponse result;
        var source = new DiagnosticSource("simulator", "local", "local");
        try
        {
            result = await GameBridge.RunAsync<AlphaResponse>(input, search.Seconds * 5 + 22, cancel);
            PlacementSample = new(source, "站位计算", new { input, result });
        }
        catch (Exception ex) when (ex is not OperationCanceledException)
        {
            PlacementSample = new(source, "站位计算", new { input, error = ex.Message });
            throw;
        }
        if (!string.IsNullOrEmpty(result.Error))
            throw new InvalidOperationException(result.Error);
        var local = await BuildLayout(result);
        if (result.Alternative is not { } other) return local;
        var model = await BuildLayout(other with { Score = result.Score, PriorityScore = result.PriorityScore });
        if (local.Evaluation.Totals.Values.Sum() != model.Evaluation.Totals.Values.Sum())
            throw new InvalidOperationException("复选方案总层数不一致");
        return local with { Alternative = model };

        async Task<AlphaLayout> BuildLayout(AlphaResponse result)
        {
            var layout = ResolveMoves(revision, stage, cap, result, transfers, search.Reassign);
            var preview = BoardDraft.CreateMap(map);
            foreach (var (target, entry) in layout)
            {
                var slot = (target.Bench ? preview.Bench : preview.Slots)[target.Index];
                slot.Unit = entry.Unit;
                if (!target.Bench) slot.JianleiBonus = entry.Source.JianleiBonus;
            }
            MarkSummons(preview.Slots, result.Summons);
            var proposed = preview.Slots.Concat(preview.Bench).Select(s => s.ToPlacement()).OfType<PlacementData>().ToArray();
            var targetBuff = preview.Slots.FirstOrDefault(s => s.JianleiBuffed);
            var evaluation = await GameBridge.EvaluateAsync(true, proposed, targetBuff == null ? null :
                new SquadBuffData(targetBuff.Row, targetBuff.Col, targetBuff.JianleiBonus), context);
            if (_revision != revision || _disposed)
                throw new InvalidOperationException("局面已变化，请重新生成。");
            if (search.Mode == "stack" && (result.Score != (search.Target == null ?
                    evaluation.Totals.Values.Sum() : evaluation.Totals.GetValueOrDefault(search.Target))
                    || search.Priority != null && result.PriorityScore != evaluation.Totals.GetValueOrDefault(search.Priority)))
                throw new InvalidOperationException("叠层复核未通过，已保留原局面。");
            return new AlphaLayout(revision, stage, cap, result, preview, transfers, evaluation, search.Reassign);
        }
    }

    private static void MarkSummons(IReadOnlyList<BoardSlot> slots, AlphaSummon[] summons)
    {
        foreach (var marker in summons)
            slots.Single(s => s.Row == marker.Row && s.Col == marker.Col).Summon =
                $"{marker.Owner}\n{marker.Name}";
    }

    internal void ApplyPlacement(AlphaLayout plan)
    {
        // 先验证并保存所有副本，再一次性写回，支持互换和多格循环移动。
        var stock = Inventory(plan.Reassign);
        if (stock.Count != plan.Inventory.Count || stock.Any(p => plan.Inventory.GetValueOrDefault(p.Key) != p.Value))
            throw new InvalidOperationException("转职库存已变化，请重新生成。");
        var layout = ResolveMoves(plan.Revision, plan.Stage, plan.Cap, plan.Result, stock, plan.Reassign);
        if (stock.Any(p => p.Value - plan.Result.Moves.Count(m => m.Transfer == p.Key) > 99))
            throw new InvalidOperationException("重分配后库存超过 99 组，请先减少输入数量。");
        var inspected = Inspected;
        var buff = _jianleiTarget;
        ClearJianleiTarget();
        foreach (var slot in Slots.Concat(Bench))
            slot.Unit = layout.TryGetValue(slot, out var entry) ? entry.Unit : null;
        foreach (var (target, entry) in layout)
        {
            if (entry.Source == inspected)
                Inspected = target;
            if (entry.Source == buff && !target.Bench)
            {
                _jianleiTarget = target;
                target.JianleiBonus = JianleiRounds;
                Notify(nameof(JianleiHint));
            }
        }
        foreach (var pair in TransferOptions)
            pair.Count = stock.GetValueOrDefault(pair.Item.Name) - plan.Result.Moves.Count(m => m.Transfer == pair.Item.Name);
        BoardChanged();
        MarkSummons(Slots, plan.Result.Summons);
        Notice = "已应用推荐站位";
    }
}
