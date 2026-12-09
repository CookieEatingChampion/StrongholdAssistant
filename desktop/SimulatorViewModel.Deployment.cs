namespace StrongholdAssistant.Desktop;

public sealed partial class SimulatorViewModel
{
    private sealed record Deployment(BoardSlot Target, Unit? Replaced, BoardSlot? Source,
        Unit? Moved, BoardSlot? PreviouslyInspected, bool FacingOnly = false);

    private Deployment? _deployment;
    private bool _showOperatorNames;
    private bool _showEquipmentNames;

    internal BoardSlot? FacingTarget => _deployment?.Target;
    public bool ChoosingFacing => _deployment != null;
    public bool CanEditInspected => HasInspected && !ChoosingFacing;
    public bool ShowOperatorNames
    {
        get => _showOperatorNames;
        set
        {
            if (!Set(ref _showOperatorNames, value))
                return;
            foreach (var card in _operators)
                card.ShowName = value;
            foreach (var draft in _drafts.Values)
                foreach (var slot in draft.Slots.Concat(draft.Bench))
                    slot.ShowName = value;
        }
    }

    public bool ShowEquipmentNames
    {
        get => _showEquipmentNames;
        set
        {
            if (!Set(ref _showEquipmentNames, value))
                return;
            foreach (var equipment in Equipment)
                equipment.ShowName = value;
        }
    }

    public IReadOnlyList<EquipmentGroup> EquipmentGroups { get; private set; } = [];

    internal bool BeginDeployment(object item, BoardSlot target)
    {
        if (_deployment != null)
            return false;

        var source = item as BoardSlot;
        var unit = item switch
        {
            OperatorCard card when CanPlace(card, target) => new Unit(card),
            BoardSlot slot when CanMove(slot, target) => slot.Unit,
            _ => null
        };
        if (unit == null)
            return false;

        if (IsSimple || target.Bench)
        {
            if (source != null)
                Move(source, target);
            else
                Place(unit.Operator, target);
            return true;
        }

        _deployment = new Deployment(target, target.Unit, source, source?.Unit, Inspected);
        if (source != null)
            source.Unit = target.Unit;
        target.Unit = unit;
        Inspected = target;
        PreviewRange();
        Notify(nameof(ChoosingFacing));
        Notify(nameof(CanStartMapTemplatePlacement));
        Notify(nameof(CanUseJianlei));
        Notify(nameof(CanEditInspected));
        return true;
    }

    internal void BeginFacingEdit(BoardSlot target)
    {
        if (IsSimple || target.Bench || !target.Occupied || ChoosingFacing)
            return;
        _deployment = new Deployment(target, target.Unit, null, null, Inspected, FacingOnly: true);
        Inspected = target;
        Notify(nameof(ChoosingFacing));
        Notify(nameof(CanStartMapTemplatePlacement));
        Notify(nameof(CanUseJianlei));
        Notify(nameof(CanEditInspected));
    }

    internal void PreviewFacing(string direction)
    {
        if (FacingTarget is { Unit: { } unit } target && unit.Direction != direction)
        {
            target.Unit = unit with { Direction = direction };
            PreviewRange();
        }
    }

    internal void FinishDeployment(bool confirm)
    {
        if (_deployment is not { } operation)
            return;
        _deployment = null;
        if (!confirm)
        {
            operation.Target.Unit = operation.Replaced;
            if (operation.Source != null)
                operation.Source.Unit = operation.Moved;
            Inspected = operation.PreviouslyInspected;
            PreviewRange();
        }
        else
        {
            if (!operation.FacingOnly)
                TransferJianlei(operation.Source, operation.Target);
            BoardChanged();
        }
        Notify(nameof(ChoosingFacing));
        Notify(nameof(CanStartMapTemplatePlacement));
        Notify(nameof(CanUseJianlei));
        Notify(nameof(CanEditInspected));
    }
}
