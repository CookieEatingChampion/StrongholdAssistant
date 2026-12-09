using Avalonia;
using Avalonia.Controls;
using Avalonia.Media;

namespace StrongholdAssistant.Desktop;

public sealed class JianleiDragGuide : Control
{
    private static readonly IPen Line = new Pen(Brush.Parse("#AD6BE0"), 3);
    private static readonly IPen Edge = new Pen(Brushes.White, 1);
    private Point? _origin;
    private Point? _tip;

    public void Update(Point? origin, Point? tip)
    {
        _origin = origin;
        _tip = tip;
        InvalidateVisual();
    }

    public override void Render(DrawingContext context)
    {
        base.Render(context);
        if (_origin is not { } origin || _tip is not { } tip)
            return;
        var delta = tip - origin;
        var length = Math.Sqrt(delta.X * delta.X + delta.Y * delta.Y);
        if (length < 2)
            return;
        var axis = new Vector(delta.X / length, delta.Y / length);
        var side = new Vector(-axis.Y, axis.X);
        context.DrawLine(Edge, origin, tip);
        context.DrawLine(Line, origin, tip);
        context.DrawLine(Line, tip, tip - axis * 13 + side * 7);
        context.DrawLine(Line, tip, tip - axis * 13 - side * 7);
    }
}
