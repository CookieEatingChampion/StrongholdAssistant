using Avalonia;
using Avalonia.Controls;
using Avalonia.Input;
using Avalonia.Interactivity;
using Avalonia.VisualTree;

namespace StrongholdAssistant.Desktop;

public sealed partial class MainWindow
{
    private sealed record Press(IPointer Pointer, Point Origin, object Item);
    private Press? _press;
    private IPointer? _dragPointer;
    private Button? _dropButton;
    private IPointer? _facingPointer;
    private bool _draggedAwayFromCenter;
    private IPointer? _jianleiPointer;
    private Point _jianleiStart;
    private Point _jianleiOrigin;
    private bool _jianleiDragged;

    private void BindBoardInteraction()
    {
        AddHandler(PointerPressedEvent, BeginPointer, RoutingStrategies.Tunnel);
        AddHandler(PointerMovedEvent, MovePointer, RoutingStrategies.Tunnel);
        AddHandler(PointerReleasedEvent, EndPointer, RoutingStrategies.Tunnel);
        AddHandler(KeyDownEvent, HandleDeploymentKey, RoutingStrategies.Tunnel);
        PointerCaptureLost += (_, e) =>
        {
            if (!ReferenceEquals(e.Source, this))
                return;
            if (_dragPointer == e.Pointer)
                ResetDrag();
            if (_facingPointer == e.Pointer)
                CancelDirection();
            if (_jianleiPointer == e.Pointer)
                ResetJianleiDrag();
        };
    }

    private static Button? FindButton(object? source) =>
        (source as Visual)?.GetSelfAndVisualAncestors().OfType<Button>().FirstOrDefault();

    private void BeginPointer(object? sender, PointerPressedEventArgs e)
    {
        _press = null;
        var point = e.GetCurrentPoint(this);
        if (point.Properties.IsLeftButtonPressed &&
            ReferenceEquals(FindButton(e.Source), JianleiButton) && _simulator.CanUseJianlei)
        {
            _jianleiPointer = e.Pointer;
            _jianleiStart = point.Position;
            _jianleiOrigin = JianleiButton.TranslatePoint(
                new Point(JianleiButton.Bounds.Width / 2, JianleiButton.Bounds.Height / 2), JianleiGuide)
                ?? e.GetPosition(JianleiGuide);
            _jianleiDragged = false;
            e.Pointer.Capture(this);
            JianleiGuide.Update(_jianleiOrigin, e.GetPosition(JianleiGuide));
            e.Handled = true;
            return;
        }
        if (_simulator.IsPlacingMapTemplate)
        {
            if (point.Properties.IsRightButtonPressed)
            {
                _simulator.CancelMapTemplatePlacement();
                e.Handled = true;
            }
            return;
        }
        if (_simulator.ChoosingFacing)
        {
            if (point.Properties.IsRightButtonPressed)
            {
                CancelDirection();
                e.Handled = true;
            }
            else if (point.Properties.IsLeftButtonPressed && new Rect(DirectionBoard.Bounds.Size).Contains(e.GetPosition(DirectionBoard)))
            {
                _facingPointer = e.Pointer;
                _draggedAwayFromCenter = false;
                e.Pointer.Capture(this);
                UpdateDirection(e.GetPosition(DirectionBoard), trackDrag: true);
                e.Handled = true;
            }
            return;
        }

        if (!point.Properties.IsLeftButtonPressed)
            return;
        var button = FindButton(e.Source);
        object? item = button?.DataContext switch
        {
            OperatorCard { Banned: false } card when button.Classes.Contains("operator") => card,
            BoardSlot { Occupied: true } slot => slot,
            EquipmentCard equipment => equipment,
            _ => null
        };
        if (item != null)
            _press = new Press(e.Pointer, point.Position, item);
    }

    private void MovePointer(object? sender, PointerEventArgs e)
    {
        if (_jianleiPointer == e.Pointer)
        {
            var dragPoint = e.GetCurrentPoint(this);
            if (!dragPoint.Properties.IsLeftButtonPressed)
            {
                ResetJianleiDrag();
                return;
            }
            var delta = dragPoint.Position - _jianleiStart;
            _jianleiDragged |= Math.Max(Math.Abs(delta.X), Math.Abs(delta.Y)) >= 6;
            JianleiGuide.Update(_jianleiOrigin, e.GetPosition(JianleiGuide));
            UpdateDropButton(_jianleiDragged ? JianleiDropTarget(dragPoint.Position) : null);
            e.Handled = true;
            return;
        }
        if (_simulator.IsPlacingMapTemplate)
            return;
        if (_simulator.ChoosingFacing)
        {
            UpdateDirection(e.GetPosition(DirectionBoard), trackDrag: _facingPointer == e.Pointer);
            return;
        }
        if (_press is not { } press || press.Pointer != e.Pointer)
            return;

        var point = e.GetCurrentPoint(this);
        if (!point.Properties.IsLeftButtonPressed)
        {
            ResetDrag();
            return;
        }
        if (_dragPointer == null)
        {
            var offset = point.Position - press.Origin;
            if (Math.Max(Math.Abs(offset.X), Math.Abs(offset.Y)) < 6)
                return;
            _dragPointer = e.Pointer;
            e.Pointer.Capture(this);
        }
        var target = ValidTarget(press.Item, point.Position);
        UpdateDropButton(target);
        UpdateDragGhost(press.Item, e.GetPosition(DragGhost), target != null);
        e.Handled = true;
    }

    private async void EndPointer(object? sender, PointerReleasedEventArgs e)
    {
        if (_jianleiPointer == e.Pointer)
        {
            var moved = _jianleiDragged;
            var jianleiTarget = moved ? JianleiDropTarget(e.GetPosition(this)) : null;
            ResetJianleiDrag();
            e.Pointer.Capture(null);
            e.Handled = true;
            if (jianleiTarget?.DataContext is BoardSlot jianleiSlot)
                _simulator.AssignJianlei(jianleiSlot);
            else if (!moved)
                await EditJianleiRoundsAsync();
            return;
        }
        if (_facingPointer == e.Pointer)
        {
            var toward = UpdateDirection(e.GetPosition(DirectionBoard), trackDrag: true);
            var confirm = toward || !_draggedAwayFromCenter;
            _facingPointer = null;
            e.Pointer.Capture(null);
            FinishDirection(confirm);
            e.Handled = true;
            return;
        }

        if (_dragPointer != e.Pointer || _press is not { } press)
        {
            _press = null;
            return;
        }
        var position = e.GetPosition(this);
        var target = ValidTarget(press.Item, position);
        ResetDrag();
        e.Pointer.Capture(null);
        e.Handled = true;
        if (target?.DataContext is BoardSlot slot)
        {
            if (press.Item is EquipmentCard equipment)
                await ApplyEquipmentAsync(equipment, slot);
            else if (_simulator.BeginDeployment(press.Item, slot) && _simulator.ChoosingFacing)
                DrawDirectionGuide();
        }
        else if (press.Item is BoardSlot source && new Rect(PoolCard.Bounds.Size).Contains(e.GetPosition(PoolCard)))
            _simulator.Remove(source);
    }

    private Button? JianleiDropTarget(Point position)
    {
        var button = FindButton(this.InputHitTest(position));
        return button?.DataContext is BoardSlot slot && _simulator.CanAssignJianlei(slot)
            ? button : null;
    }

    private void ResetJianleiDrag()
    {
        _jianleiPointer = null;
        _jianleiDragged = false;
        JianleiGuide.Update(null, null);
        UpdateDropButton(null);
    }

    private void CancelJianleiDrag()
    {
        var pointer = _jianleiPointer;
        ResetJianleiDrag();
        pointer?.Capture(null);
    }

    private Button? ValidTarget(object item, Point position)
    {
        var button = FindButton(this.InputHitTest(position));
        if (button?.DataContext is not BoardSlot slot)
            return null;
        return item switch
        {
            OperatorCard card when _simulator.CanPlace(card, slot) => button,
            BoardSlot source when _simulator.CanMove(source, slot) => button,
            EquipmentCard when _simulator.CanEquip(slot) => button,
            _ => null
        };
    }

    private void UpdateDragGhost(object item, Point position, bool valid) =>
        DragGhost.Update(item switch
        {
            OperatorCard card => card.Portrait,
            BoardSlot { Operator: { } op } => op.Portrait,
            _ => null
        }, item switch
        {
            OperatorCard card => card.Name,
            BoardSlot { Unit: { } unit } => unit.Elite ? $"{unit.Operator.Name} · 精锐" : unit.Operator.Name,
            _ => null
        }, position, valid);

    private void UpdateDropButton(Button? button)
    {
        if (button == _dropButton)
            return;
        _dropButton?.Classes.Set("drop-ready", false);
        _dropButton = button;
        _dropButton?.Classes.Set("drop-ready", true);
    }

    private void ResetDrag()
    {
        _press = null;
        _dragPointer = null;
        UpdateDropButton(null);
        DragGhost.Reset();
    }

    private (Point Center, double Size)? DirectionAnchor()
    {
        if (_simulator.FacingTarget is not { } slot)
            return null;
        var button = BoardSurface.GetVisualDescendants().OfType<Button>()
            .FirstOrDefault(item => ReferenceEquals(item.DataContext, slot));
        return button?.TranslatePoint(new Point(button.Bounds.Width / 2, button.Bounds.Height / 2), DirectionBoard) is { } center
            ? (center, button.Bounds.Width) : null;
    }

    private bool UpdateDirection(Point point, bool trackDrag)
    {
        if (DirectionAnchor() is not { } anchor)
            return false;
        var delta = point - anchor.Center;
        if (Math.Max(Math.Abs(delta.X), Math.Abs(delta.Y)) < Math.Clamp(anchor.Size * .29, 11, 22))
            return false;

        if (trackDrag)
            _draggedAwayFromCenter = true;
        var direction = Math.Abs(delta.X) >= Math.Abs(delta.Y)
            ? (delta.X > 0 ? "right" : "left")
            : (delta.Y > 0 ? "down" : "up");
        _simulator.PreviewFacing(direction);
        DrawDirectionGuide();
        return true;
    }

    private void DrawDirectionGuide()
    {
        if (DirectionAnchor() is not { } anchor)
        {
            DirectionBoard.Update(null);
            return;
        }
        DirectionBoard.Update(anchor.Center, Math.Clamp(anchor.Size * 1.33, 58, 114),
            _simulator.FacingTarget?.Unit?.Direction ?? "right");
    }

    private void FinishDirection(bool confirm)
    {
        _simulator.FinishDeployment(confirm);
        DirectionBoard.Update(null);
    }

    private void CancelDirection()
    {
        var pointer = _facingPointer;
        _facingPointer = null;
        pointer?.Capture(null);
        FinishDirection(false);
    }

    private void HandleDeploymentKey(object? sender, KeyEventArgs e)
    {
        if (_simulator.IsPlacingMapTemplate)
        {
            if (e.Key == Key.Escape)
                _simulator.CancelMapTemplatePlacement();
            else if (e.Key == Key.R && e.KeyModifiers.HasFlag(KeyModifiers.Control))
                _simulator.RotateMapTemplate();
            else if (e.Key == Key.F && e.KeyModifiers.HasFlag(KeyModifiers.Control))
                _simulator.FlipMapTemplate();
            else
                return;
            e.Handled = true;
            return;
        }
        if (!_simulator.ChoosingFacing)
            return;
        if (e.Key == Key.Escape)
            CancelDirection();
        else if (e.Key == Key.Enter)
            FinishDirection(true);
        else
            return;
        e.Handled = true;
    }

    private void CancelFacingClick(object? sender, RoutedEventArgs e) => CancelDirection();

    private void StartFacingEdit(object? sender, RoutedEventArgs e)
    {
        if (_simulator.Inspected is not { } slot)
            return;
        _simulator.BeginFacingEdit(slot);
        DrawDirectionGuide();
    }

    private void LeaveBoardTab(object? sender, SelectionChangedEventArgs e)
    {
        if (e.Source != WorkspaceTabs || WorkspaceTabs.SelectedIndex == 0)
            return;
        if (_simulator.ChoosingFacing)
            CancelDirection();
        _simulator.CancelMapTemplatePlacement();
        CancelJianleiDrag();
        if (WorkspaceTabs.SelectedIndex == 2)
            _ = RecommendationPage.LoadAsync(OpeningPage.RecommendationContext);
    }
}
