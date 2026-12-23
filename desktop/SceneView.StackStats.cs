using Avalonia.Controls;
using Avalonia.Media;

namespace StrongholdAssistant.Desktop;

public sealed partial class SceneView
{
    private TextBlock? liveStats;
    private LiveBond[] lastBonds = [];

    private void RefreshBonds(LiveBond[] rows)
    {
        if (liveStats == null || ReferenceEquals(rows,lastBonds)) return;
        if (rows.Length == 0 && lastBonds.Length != 0) return;
        lastBonds = rows;
        liveStats.Text = rows.Length == 0 ? "实况盟约待同步" :
            (rows.Length == 26 ? "实况盟约" : "实况盟约 · 部分同步") + "\n" +
            string.Join("\n", rows.OrderByDescending(b => b.Active).ThenByDescending(b => b.People)
                .ThenByDescending(b => b.Stacks).Select(b =>
                    $"{b.Name}   {b.Stacks} 层 · {b.People} 人 · {(b.Active ? "已激活" : "未激活")}"));
    }

    private CancellationTokenSource? stackStatsRequest;

    private async Task UpdateStackStatsAsync(StackPanel panel, ReviewedUnit[] units, int round, string label)
    {
        stackStatsRequest?.Cancel();
        panel.Children.Clear();
        var status = new TextBlock { Text = label, TextWrapping = TextWrapping.Wrap };
        panel.Children.Add(status);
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
            status.Text = label + " · 本回合叠层上限";
            foreach (var line in SimulatorViewModel.LinesFor(result))
            {
                var entry = new TextBlock { Text = line.Label, TextWrapping = TextWrapping.Wrap };
                ToolTip.SetTip(entry, line.Hint);
                panel.Children.Add(entry);
            }
        }
        catch (OperationCanceledException) when (source.IsCancellationRequested) { }
        catch (Exception ex) { if (!source.IsCancellationRequested) status.Text = ex.Message; }
        finally { if (stackStatsRequest == source) stackStatsRequest = null; }
    }
}
