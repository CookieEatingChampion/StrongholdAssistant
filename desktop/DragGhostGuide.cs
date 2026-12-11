using System.Globalization;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Media;
using Avalonia.Media.Imaging;

namespace StrongholdAssistant.Desktop;

/// <summary>拖动干员时跟随指针的半透明虚影。</summary>
public sealed class DragGhostGuide : Control
{
    private const double PortraitSize = 54;
    private static readonly IBrush Backdrop = Brush.Parse("#D91A2433");
    private static readonly IBrush CaptionBackdrop = Brush.Parse("#CC111A24");
    private static readonly IBrush ValidFrame = Brush.Parse("#39BD8F");
    private static readonly IBrush InvalidFrame = Brush.Parse("#D65A52");
    private Bitmap? _portrait;
    private string _caption = "";
    private Point? _position;
    private Vector _motion = new(1, 1);
    private bool _valid = true;

    public void Update(Bitmap? portrait, string? caption, Point? position, bool valid)
    {
        if (portrait == null || position == null)
        {
            Reset();
            return;
        }
        if (_position is { } previous && previous != position.Value)
        {
            var delta = position.Value - previous;
            var length = Math.Sqrt(delta.X * delta.X + delta.Y * delta.Y);
            if (length > .5)
                _motion = new Vector(delta.X / length, delta.Y / length);
        }
        _portrait = portrait;
        _caption = caption ?? "";
        _position = position;
        _valid = valid;
        InvalidateVisual();
    }

    public void Reset()
    {
        if (_position == null && _portrait == null)
            return;
        _position = null;
        _portrait = null;
        _caption = "";
        _motion = new Vector(1, 1);
        InvalidateVisual();
    }

    public override void Render(DrawingContext context)
    {
        base.Render(context);
        if (_position is not { } position || _portrait is not { } portrait)
            return;

        for (var index = 3; index >= 1; index--)
        {
            var echo = position - new Vector(_motion.X * 9 * index, _motion.Y * 9 * index);
            DrawPortrait(context, portrait, echo, PortraitSize - index * 1.5, null, .06 + (3 - index) * .035);
        }
        DrawPortrait(context, portrait, position, PortraitSize,
            _valid ? ValidFrame : InvalidFrame, .82);
        DrawCaption(context, position);
    }

    private static void DrawPortrait(DrawingContext context, Bitmap portrait, Point center,
        double size, IBrush? frame, double opacity)
    {
        var rect = new Rect(center.X - size / 2, center.Y - size / 2, size, size);
        using (context.PushOpacity(opacity))
        {
            context.DrawRectangle(Backdrop, null, rect, 9, 9);
            context.DrawImage(portrait, rect.Deflate(3));
            if (frame != null)
                context.DrawRectangle(null, new Pen(frame, 2), rect, 9, 9);
        }
    }

    private void DrawCaption(DrawingContext context, Point position)
    {
        if (string.IsNullOrEmpty(_caption))
            return;
        var text = new FormattedText(_caption, CultureInfo.CurrentCulture, FlowDirection.LeftToRight,
            new Typeface(FontFamily.Default, FontStyle.Normal, FontWeight.SemiBold, FontStretch.Normal),
            11, Brushes.White);
        var left = position.X - text.Width / 2;
        var top = position.Y + PortraitSize / 2 + 3;
        var background = new Rect(left - 4, top - 2, text.Width + 8, text.Height + 4);
        using (context.PushOpacity(.9))
        {
            context.DrawRectangle(CaptionBackdrop, null, background, 4, 4);
            context.DrawText(text, new Point(left, top));
        }
    }
}
