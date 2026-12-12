using System.Diagnostics;
using Avalonia.Controls;
using Avalonia.Interactivity;

namespace StrongholdAssistant.Desktop;

public sealed partial class RecommendationCardView : UserControl
{
    public RecommendationCardView() => InitializeComponent();

    private void ImportLineup(object? sender, RoutedEventArgs e)
    {
        if (DataContext is RecommendationCard card && TopLevel.GetTopLevel(this) is MainWindow window)
            window.ImportLineup(card);
    }

    private void ToggleStages(object? sender, RoutedEventArgs e)
    {
        if (DataContext is RecommendationCard card)
            card.ActiveStages = card.ActiveStages == null ? card.DisplayStages : null;
    }

    private void OpenSource(object? sender, RoutedEventArgs e)
    {
        if (DataContext is not RecommendationCard card || !card.HasSourceUrl)
            return;
        try { Process.Start(new ProcessStartInfo(card.Url) { UseShellExecute = true }); }
        catch (Exception error) { card.OpenError = $"无法打开来源：{error.Message}"; }
    }
}
