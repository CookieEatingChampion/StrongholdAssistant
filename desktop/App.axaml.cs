using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Controls.ApplicationLifetimes;
using Avalonia.Layout;
using Avalonia.Controls.Templates;
using Avalonia.Markup.Xaml;

namespace StrongholdAssistant.Desktop;

public sealed partial class App : Application
{
    public override void Initialize()
    {
        AvaloniaXamlLoader.Load(this);
        ComboBox.IsDropDownOpenProperty.Changed.AddClassHandler<ComboBox>((box, _) =>
        {
            box.EffectiveViewportChanged -= AlignDropdown;
            if (box.IsDropDownOpen) box.EffectiveViewportChanged += AlignDropdown;
        });
    }

    private static void AlignDropdown(object? sender, EffectiveViewportChangedEventArgs e)
    {
        if (sender is not ComboBox { IsDropDownOpen: true } box) return;
        if (!e.EffectiveViewport.Intersects(new Rect(box.Bounds.Size)))
        {
            box.IsDropDownOpen = false;
            return;
        }
        // Scrolling moves an ancestor without changing the ComboBox's own layout bounds.
        // Reapply the anchor to refresh the native popup position without resetting selection.
        if (box.GetTemplateDescendants().OfType<Popup>().FirstOrDefault() is { IsOpen: true } popup)
        {
            var original = popup.PlacementRect;
            popup.SetCurrentValue(Popup.PlacementRectProperty,
                original == null ? new Rect((popup.PlacementTarget ?? box).Bounds.Size) : null);
            popup.SetCurrentValue(Popup.PlacementRectProperty, original);
        }
    }

    public override void OnFrameworkInitializationCompleted()
    {
        if (ApplicationLifetime is IClassicDesktopStyleApplicationLifetime desktop)
        {
            desktop.Exit += (_, _) => AlphaArkService.Stop();
            desktop.MainWindow = new MainWindow();
            _ = AlphaArkService.EnsureAsync();
        }

        base.OnFrameworkInitializationCompleted();
    }
}
