using Avalonia.Controls;
using Avalonia.Media;

namespace StrongholdAssistant.Desktop;

public sealed partial class SceneView
{
    private LiveBond[] lastBonds = [];
    private BoardEvaluation? stackEvaluation;
    private bool showingRecommendation;
    private CancellationTokenSource? stackStatsRequest;

    private void RefreshBonds(LiveBond[] rows)
    {
        if (!StackStatistics.IsVisible || ReferenceEquals(rows, lastBonds) || rows.Length == 0) return;
        lastBonds = rows;
        RenderBondRows();
    }

    private static string StackValue(int? stacks, int? gain)
    {
        var current = stacks?.ToString() ?? "—";
        return gain.HasValue ? $"{current}（+{gain}）" : current;
    }

    private void RenderBondRows() => RenderBondRows(BondRows, lastBonds, stackEvaluation, showingRecommendation);

    internal static void RenderBondRows(StackPanel panel, LiveBond[] bonds, BoardEvaluation? evaluation, bool recommended)
    {
        panel.Children.Clear();
        var gains = recommended ? evaluation?.Totals : null;
        var live = bonds.ToDictionary(b => b.Name);
        var names = live.Keys.Union(gains?.Keys.AsEnumerable() ?? [])
            .OrderByDescending(name => gains?.GetValueOrDefault(name) > 0)
            .ThenByDescending(name => live.GetValueOrDefault(name)?.Active)
            .ThenByDescending(name => live.GetValueOrDefault(name)?.People)
            .ThenByDescending(name => live.GetValueOrDefault(name)?.Stacks);
        if (live.Count < 26)
            panel.Children.Add(new TextBlock { Text = live.Count == 0 ? "实况盟约待同步" : "实况盟约 · 部分同步" });
        foreach (var name in names)
        {
            var bond = live.GetValueOrDefault(name);
            var value = StackValue(bond?.Stacks, gains?.GetValueOrDefault(name));
            var state = bond == null ? "待同步" : $"{bond.People}人 {(bond.Active ? "已激活" : "未激活")}";
            var row = new Grid { ColumnDefinitions = new ColumnDefinitions("59,*,Auto"), Width = 210,
                Opacity = bond?.Active == true || gains?.GetValueOrDefault(name) > 0 ? 1 : .72 };
            var number = new TextBlock { Text = value, FontSize = 13, FontWeight = FontWeight.SemiBold };
            var activity = new TextBlock { Text = state, FontSize = 12 };
            Grid.SetColumn(activity, 2);
            row.Children.Add(new TextBlock { Text = name, FontSize = 13 });
            var amount = new Viewbox { Child = number, StretchDirection = StretchDirection.DownOnly,
                HorizontalAlignment = Avalonia.Layout.HorizontalAlignment.Left };
            Grid.SetColumn(amount, 1);
            row.Children.Add(amount);
            row.Children.Add(activity);
            var view = new Viewbox { Child = row, Stretch = Stretch.Uniform };
            var detail = evaluation?.ByBond?.GetValueOrDefault(name) ?? [];
            ToolTip.SetTip(view, string.Join("\n", new[] { $"{name} · 实况 {bond?.Stacks.ToString() ?? "—"} 层 · {state}" }
                .Concat(detail)));
            panel.Children.Add(view);
        }
        foreach (var pending in evaluation?.Pending ?? [])
            panel.Children.Add(new TextBlock { Text = pending, TextWrapping = TextWrapping.Wrap });
    }

    private async Task UpdateStackStatsAsync(ReviewedUnit[] units, int round, bool recommended)
    {
        stackStatsRequest?.Cancel();
        showingRecommendation = recommended;
        stackEvaluation = null;
        RenderBondRows();
        var status = StackStatus;
        var label = recommended ? "推荐站位" : "当前站位";
        if (_simulator?.Catalog is not { } catalog || _simulator.SessionMap is not { } map || round < 1)
        {
            status.Text = "等待地图与回合同步";
            return;
        }

        var placements = new List<PlacementData>();
        foreach (var unit in units)
        {
            var op = catalog.Operators.FirstOrDefault(o => o.Name == unit.Name);
            bool bench = unit.Row < 0;
            int index = bench ? unit.Col : unit.Row * map.Columns + unit.Col;
            var tile = bench ? null : map.Tiles.ElementAtOrDefault(index);
            var gear = unit.Equipment ?? [];
            if (op == null || unit.Elite == null || (!bench && tile == null) ||
                gear.Any(name => !catalog.Equipment.Any(e => e.Name == name)))
            {
                status.Text = "等待干员身份、装备与位置同步";
                return;
            }
            placements.Add(new(op.Id, tile?.Row ?? -1, tile?.Col ?? unit.Col,
                bench, index, unit.Elite.Value, unit.Direction ?? "", gear, null));
        }

        using var source = stackStatsRequest = new CancellationTokenSource();
        status.Text = label + " · 正在计算";
        try
        {
            await Task.Delay(250, source.Token);
            var result = await GameBridge.RunAsync<BoardEvaluation>(new
            {
                action = "evaluate", full = true, units = placements,
                context = _simulator.Conditions with { Turn = round, Level = displayedRoster?.Shop?.Level ?? _simulator.Conditions.Level }
            }, 30, source.Token);
            if (source.IsCancellationRequested) return;
            stackEvaluation = result;
            status.Text = recommended ? "实况层数（+本回合上限）" : "当前站位 · 实况层数";
            RenderBondRows();
        }
        catch (OperationCanceledException) when (source.IsCancellationRequested) { }
        catch (Exception ex) { if (!source.IsCancellationRequested) status.Text = ex.Message; }
        finally { if (stackStatsRequest == source) stackStatsRequest = null; }
    }
}
