using System.Diagnostics;
using Avalonia.Controls;
using Avalonia.Interactivity;

namespace StrongholdAssistant.Desktop;

public sealed partial class RecommendationCardView : UserControl
{
    public RecommendationCardView()
    {
        InitializeComponent();
        SizeChanged += (_, e) =>
        {
            if (e.NewSize.Width == e.PreviousSize.Width) return;
            if (Classes.Contains("compact"))
            {
                if (Heading.RowDefinitions.Count == 2) Heading.RowDefinitions.Add(new RowDefinition(GridLength.Auto));
                Grid.SetRow(CardActions, 2);
                Grid.SetColumn(CardActions, 0);
                Grid.SetColumnSpan(CardActions, 4);
                CardActions.Orientation = Avalonia.Layout.Orientation.Horizontal;
                return;
            }
            bool narrow = e.NewSize.Width < 855;
            Metrics.IsVisible = e.NewSize.Width >= 972;
            Heading.ColumnDefinitions[0].Width = narrow ? GridLength.Star : new GridLength(226);
            Heading.ColumnDefinitions[1].Width = narrow ? GridLength.Auto : GridLength.Star;
            Grid.SetRow(Roster, narrow ? 1 : 0);
            Grid.SetColumn(Roster, narrow ? 0 : 1);
            Grid.SetColumnSpan(Roster, narrow ? 4 : 1);
        };
    }

    private void SetTarget(object? sender, RoutedEventArgs e)
    {
        if (DataContext is RecommendationCard card && TopLevel.GetTopLevel(this) is MainWindow window)
            window.SetTarget(card);
    }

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
