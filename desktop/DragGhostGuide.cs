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
    private readonly TranslateTransform _offset = new();
    public DragGhostGuide() => RenderTransform = _offset;
    private bool _valid = true;

    public void Update(Bitmap? portrait, string? caption, Point? position, bool valid)
    {
        if (portrait == null || position == null)
        {
            Reset();
            return;
        }
        _offset.X = position.Value.X;
        _offset.Y = position.Value.Y;
        if (_portrait == portrait && _caption == caption && _valid == valid) return;
        _portrait = portrait;
        _caption = caption ?? "";
        _valid = valid;
        InvalidateVisual();
    }

    public void Reset()
    {
        if (_portrait == null) return;
        _portrait = null;
        _caption = "";
        InvalidateVisual();
    }

    public override void Render(DrawingContext context)
    {
        base.Render(context);
        if (_portrait is not { } portrait) return;
        var position = new Point(0, 0);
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
