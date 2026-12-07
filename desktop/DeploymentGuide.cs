using Avalonia;
using Avalonia.Controls;
using Avalonia.Media;

namespace StrongholdAssistant.Desktop;

public sealed class DeploymentGuide : Control
{
    private static readonly IBrush Area = Brush.Parse("#28112C49");
    private static readonly IBrush Sector = Brush.Parse("#873C82C8");
    private static readonly IPen Outline = new Pen(Brushes.White, 2);
    private static readonly IPen Arrow = new Pen(Brushes.White, 2.5);
    private Point? _center;
    private double _radius;
    private string _direction = "right";

    public void Update(Point? center, double radius = 0, string direction = "right")
    {
        _center = center;
        _radius = radius;
        _direction = direction;
        InvalidateVisual();
    }

    public override void Render(DrawingContext context)
    {
        base.Render(context);
        if (_center is not { } center)
            return;

        var r = _radius;
        Point[] points =
        [
            center + new Vector(0, -r), center + new Vector(r, 0),
            center + new Vector(0, r), center + new Vector(-r, 0)
        ];
        context.DrawGeometry(Area, Outline, Polygon(points));
        var index = _direction switch { "up" => 0, "down" => 2, "left" => 3, _ => 1 };
        var vertex = points[index];
        context.DrawGeometry(Sector, null, Polygon(
            [center, Midpoint(vertex, points[(index + 3) % 4]), vertex, Midpoint(vertex, points[(index + 1) % 4])]));
        context.DrawEllipse(null, Outline, center, r * .14, r * .14);

        var axis = (vertex - center) / r;
        var perpendicular = new Vector(-axis.Y, axis.X);
        var tip = center + axis * (r * .74);
        var tail = tip - axis * 12;
        context.DrawLine(Arrow, tail + perpendicular * 9, tip);
        context.DrawLine(Arrow, tip, tail - perpendicular * 9);
    }

    private static Point Midpoint(Point a, Point b) => a + (b - a) / 2;

    private static StreamGeometry Polygon(IReadOnlyList<Point> points)
    {
        var geometry = new StreamGeometry();
        using var path = geometry.Open();
        path.BeginFigure(points[0], true);
        for (var index = 1; index < points.Count; index++)
            path.LineTo(points[index]);
        path.EndFigure(true);
        return geometry;
    }
}
