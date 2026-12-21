namespace StrongholdAssistant.Desktop;

public sealed partial class SimulatorViewModel
{
    private RecommendationCard? _following;
    private int _stageIndex = -1;
    private int _round;
    public bool FollowingRounds => _following != null;
    public string RoundLabel => _round > 0 ? $"第 {_round} 回合" : "等待回合识别";

    internal void StopFollowing()
    {
        _following = null;
        _stageIndex = -1;
        Notify(nameof(FollowingRounds));
    }

    internal void SetRound(int round)
    {
        if (_round == round) return;
        _round = round;
        Notify(nameof(RoundLabel));
        if (Target != null) TargetOperatorsChanged?.Invoke();
        if (_following is { } card && IsSimple)
            ApplyStage(card, false);
    }

    internal bool ImportLineup(RecommendationCard card) => ApplyStage(card, true);

    private bool ApplyStage(RecommendationCard card, bool initial)
    {
        if (card.DisplayStages.Length == 0)
        {
            card.OpenError = "该阵容没有可导入的干员";
            return false;
        }
        int round = Math.Max(1, _round);
        int index = card.Stages.Select((stage, i) => (stage, i))
            .Where(x => x.stage.StartRound <= round)
            .OrderByDescending(x => x.stage.EndRound == 0 || x.stage.EndRound >= round)
            .ThenByDescending(x => x.stage.StartRound)
            .Select(x => x.i).FirstOrDefault();
        if (!initial && index == _stageIndex) return false;
        var stage = card.DisplayStages[index];
        var reserves = new Queue<OperatorCard>(stage.Bench.Select(entry => entry.Operator)
            .OfType<OperatorCard>().Where(op => !op.Banned).Distinct());
        var lineup = new List<Unit>();
        var changes = new List<string>();
        foreach (var entry in stage.Units)
        {
            var op = entry.Operator;
            if (op == null || op.Banned)
            {
                if (!reserves.TryDequeue(out op))
                {
                    changes.Add($"{entry.Name} 无可用备选");
                    continue;
                }
                changes.Add($"{entry.Name} → {op.Name}");
            }
            var gear = new List<EquipmentCard>();
            foreach (var name in entry.Data.Equipment ?? [])
            {
                var item = Equipment.FirstOrDefault(eq => eq.Name == name);
                if (item != null && gear.Count < 2) gear.Add(item);
                else changes.Add($"未装配 {name}");
            }
            lineup.Add(new Unit(op, op == entry.Operator && entry.Data.Elite > 0, "right", gear.ToArray(), null));
        }
        if (initial && lineup.Count == 0)
        {
            card.OpenError = "该阶段没有可用干员，请检查禁用和备选";
            return false;
        }
        card.OpenError = "";
        Clear();
        Board = Boards[0];
        Inspected = null;
        if (_selected is { } selected) Select(selected);
        var slots = Slots.Concat(Bench).ToArray();
        for (int i = 0; i < slots.Length; i++)
            slots[i].Unit = i < lineup.Count ? lineup[i] : null;
        if (lineup.Count > slots.Length) changes.Add($"超出容量 {lineup.Count - slots.Length} 人");
        _following = card.Stages.Any(stage => stage.StartRound > 0) && card.Stages.Length > 1 ? card : null;
        _stageIndex = index;
        Notify(nameof(FollowingRounds));
        BoardChanged();
        Notice = $"{card.Title} · {stage.Name}" +
            (changes.Count > 0 ? " · " + string.Join("，", changes) : "");
        return true;
    }
}
