namespace StrongholdAssistant.Desktop;

public sealed partial class SimulatorViewModel
{
    private BoardSlot? _jianleiTarget;
    private int _jianleiRounds = 10;

    public int JianleiRounds => _jianleiRounds;
    public bool CanUseJianlei => IsFullMap && !Loading && !ChoosingFacing && !IsPlacingMapTemplate;
    public string JianleiHint => _jianleiTarget is { Unit: { } unit }
        ? $"坚雷分队 · 第{JianleiRounds}回合 · 当前目标：{unit.Operator.Name}。点击修改回合数，拖到其他场上干员可替换目标"
        : $"坚雷分队 · 第{JianleiRounds}回合 · 点击修改回合数，拖到场上干员赋予战斗中叠层上限+{JianleiRounds}";

    internal bool CanAssignJianlei(BoardSlot slot) => CanUseJianlei &&
        !slot.Bench && slot.Occupied && Slots.Contains(slot);

    internal void SetJianleiRounds(int rounds)
    {
        rounds = Math.Clamp(rounds, 1, 999);
        if (_jianleiRounds == rounds)
            return;
        _jianleiRounds = rounds;
        Notify(nameof(JianleiRounds));
        Notify(nameof(JianleiHint));
        if (_jianleiTarget is { } target)
        {
            target.JianleiBonus = rounds;
            BoardChanged();
        }
        Notice = $"坚雷分队已设为第 {rounds} 回合";
    }

    internal void AssignJianlei(BoardSlot target)
    {
        if (!CanAssignJianlei(target))
            return;
        ClearJianleiTarget();
        _jianleiTarget = target;
        target.JianleiBonus = JianleiRounds;
        Notify(nameof(JianleiHint));
        BoardChanged();
        Notice = $"坚雷分队已赋予 {target.Operator?.Name} · 战斗中叠层上限 +{JianleiRounds}";
    }

    internal void ClearJianleiTarget()
    {
        if (_jianleiTarget is not { } target)
            return;
        target.JianleiBonus = 0;
        _jianleiTarget = null;
        Notify(nameof(JianleiHint));
    }

    private void EnsureJianleiTarget()
    {
        if (_jianleiTarget is { } target && (target.Empty || !Slots.Contains(target)))
            ClearJianleiTarget();
    }

    private void TransferJianlei(BoardSlot? source, BoardSlot target)
    {
        if (_jianleiTarget == source && source != null)
        {
            ClearJianleiTarget();
            if (!target.Bench)
            {
                _jianleiTarget = target;
                target.JianleiBonus = JianleiRounds;
                Notify(nameof(JianleiHint));
            }
        }
        else if (_jianleiTarget == target)
        {
            ClearJianleiTarget();
            if (source is { Bench: false })
            {
                _jianleiTarget = source;
                source.JianleiBonus = JianleiRounds;
                Notify(nameof(JianleiHint));
            }
        }
    }
}
