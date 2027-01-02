using Avalonia;
using Avalonia.Controls;
using Avalonia.Media;

namespace StrongholdAssistant.Desktop;

internal sealed record AdviceCard(string Kind, string Action, string Reason, string Next, string[] Names,
    int Cost, int Left, double? Weight, double? Logit, string[] Intents, int? UnitIndex = null, int? Row = null, int? Col = null, int? Index = null, int? GearSlot = null);
internal sealed record AdvicePlan(string? Target, int Start, string Title, string Detail);
internal sealed record AdviceReport(string Text, AdviceCard[] Cards, string? Explanation, AdvicePlan? Plan, string? CoachPhase = null, int? LevelRank = null, string[]? Preview=null)
{
    internal Control Render(SimulatorViewModel sim)
    {
        var list = new StackPanel { Spacing = 7 };
        if (LevelRank is >5)
            list.Children.Add(new TextBlock { Text = $"升本 · 可执行候选第 {LevelRank} 位", TextWrapping = TextWrapping.Wrap });
        if (Plan != null)
        {
            list.Children.Add(new TextBlock { Text = "本地规划   ·   " + Plan.Title, FontSize = 16,
                FontWeight = FontWeight.Bold, TextWrapping = TextWrapping.Wrap });
            list.Children.Add(new TextBlock { Text = Plan.Detail, TextWrapping = TextWrapping.Wrap });
        }
        var first = true;
        if (Cards.Length>0)
            list.Children.Add(new TextBlock { Text = Cards[0].Weight.HasValue
                ? "卫戍模型 AlphaArk   ·   单步排序，意图由本地推演" : "本地规则推演", FontWeight = FontWeight.Bold,
                TextWrapping = TextWrapping.Wrap });
        if (!string.IsNullOrEmpty(Explanation))
            list.Children.Add(new SelectableTextBlock { Text = Explanation, TextWrapping = TextWrapping.Wrap });
        foreach (var card in Cards)
        {
            var accent = first ? Color.Parse("#2563CB") : Color.Parse("#7795BC");
            var body = new StackPanel { Spacing = 4 };
            var head = new WrapPanel { ItemSpacing = 6 };
            foreach (var name in card.Names)
            {
                var op = sim.Catalog?.Operators.FirstOrDefault(o => o.Name == name);
                if (op == null || sim.FindOperator(op.Id)?.Portrait is not { } icon) continue;
                var avatar = new Image { Width = 36, Height = 36, Source = icon };
                ToolTip.SetTip(avatar,name);
                head.Children.Add(avatar);
            }
            head.Children.Add(new TextBlock { Text = (first ? "首选  " : "备选  ") + card.Action,
                FontWeight = FontWeight.SemiBold, VerticalAlignment = Avalonia.Layout.VerticalAlignment.Center,
                TextWrapping = TextWrapping.Wrap });
            body.Children.Add(head);
            var tags = new WrapPanel { ItemSpacing = 5, LineSpacing = 4 };
            foreach (var intent in card.Intents)
            {
                bool primary = tags.Children.Count == 0;
                tags.Children.Add(new Border { CornerRadius = new CornerRadius(5), Padding = new Thickness(7,2),
                    Background = new SolidColorBrush(accent, primary ? 0.28 : 0.10),
                    Child = new TextBlock { Text = intent, FontSize = 12,
                        FontWeight = primary ? FontWeight.SemiBold : FontWeight.Normal } });
            }
            body.Children.Add(tags);
            body.Children.Add(new TextBlock { Text = $"支出 {card.Cost}  ·  余额 ≥ {card.Left}" +
                (card.Weight is double w ? "  ·  相对权重 " + (w<0.1 ? "<0.1%" : w>99.9 && Cards.Length>1 ? ">99.9%" : $"{w:0.#}%") : "  ·  规则估算"), TextWrapping = TextWrapping.Wrap });
            if (card.Weight is double weight)
            {
                var bar = new ProgressBar { Value = weight, Maximum = 100, Height = 5, Foreground = new SolidColorBrush(accent) };
                ToolTip.SetTip(bar,$"候选分数 {card.Logit:0.00}，经 softmax 归一化。不是胜率。");
                body.Children.Add(bar);
            }
            body.Children.Add(new SelectableTextBlock { Text = card.Reason, TextWrapping = TextWrapping.Wrap });
            body.Children.Add(new SelectableTextBlock { Text = "规则推演  " + card.Next, TextWrapping = TextWrapping.Wrap });
            list.Children.Add(new Border { Background = new SolidColorBrush(accent,first ? 0.12 : 0.06),
                BorderBrush = new SolidColorBrush(accent), BorderThickness = new Thickness(3,0,0,0),
                Padding = new Thickness(10,8), CornerRadius = new CornerRadius(6), Child = body });
            first = false;
        }
        return list;
    }
}
