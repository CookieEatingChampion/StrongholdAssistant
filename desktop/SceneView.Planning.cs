using Avalonia.Controls;

namespace StrongholdAssistant.Desktop;

public sealed partial class SceneView
{
    private CancellationTokenSource? planning;
    private void CancelPlan()
    {
        planning?.Cancel();
        planning = null;
    }

    private RoundContext LiveConditions => _simulator!.Conditions with
    {
        Investor = lastBonds.FirstOrDefault(b => b.Name == "投资人")?.Stacks ?? 0
    };

    internal static async Task<(ReviewedUnit[] Units, int? Score, string Summary, string? Detail)> PlanAsync(
        GameCatalog catalog, MapData map, CurrentRoster live, RoundContext conditions, CancellationToken token, string? priority = null, bool flexible = true)
    {
        var units = new List<PlacementData>();
        var origins = new Dictionary<(int,int), CurrentPiece>();
        var cells = map.Tiles.Select((t,i) => (t,i)).ToDictionary(p => (p.t.Row,p.t.Col));
        foreach (var piece in live.Units)
        {
            bool bench = piece.Row < 0;
            int index = bench ? piece.Col : piece.Row * map.Columns + piece.Col;
            var tile = bench ? null : map.Tiles.ElementAtOrDefault(index);
            var op = catalog.Operators.FirstOrDefault(o => o.Name == piece.Name);
            if ((bench ? index is < 0 or >= 10 : tile is not { Deployable: true }) || op == null || piece.Elite == null ||
                piece.Equipment.Any(name => !catalog.Equipment.Any(e => e.Name == name)))
                throw new InvalidDataException("请核对地图、干员身份和装备后再计算");
            int row = tile?.Row ?? -1;
            int col = tile?.Col ?? piece.Col;
            origins.Add((row,col),piece);
            units.Add(new(op.Id,row,col,bench,index,piece.Elite.Value,piece.Direction,piece.Equipment,null));
        }
        int fielded = units.Count(u => !u.Bench);
        if (units.Count == 0 || fielded > 9) throw new InvalidDataException("请核对阵容人数");
        var result = await GameBridge.RunAsync<AlphaResponse>(new
        {
            action = "alphaPlacement", mode = "stack", priority, stage = map.Id, units, locked = false,
            context = conditions with { Turn = live.Round, Level = live.Shop?.Level ?? conditions.Level }, personnel = fielded == 9,
            seconds = 1, compareModel = false, liveWave = live.Wave ?? [], flexible
        }, 28, token);
        if (!string.IsNullOrEmpty(result.Error)) throw new InvalidDataException(result.Error);
        var target = new HashSet<(int,int)>();
        var output = new List<ReviewedUnit>();
        foreach (var move in result.Moves)
        {
            if (!origins.Remove((move.FromRow,move.FromCol),out var piece) ||
                !cells.TryGetValue((move.Row,move.Col),out var dest) || !dest.t.Deployable ||
                !target.Add((move.Row,move.Col))) throw new InvalidDataException("建议与地图不匹配");
            output.Add(new(dest.i / map.Columns,dest.i % map.Columns,piece.Name,piece.Elite,move.Direction,piece.Equipment));
        }
        var remaining = origins.Values.ToArray();
        var occupiedBench = remaining.Where(u => u.Row < 0).Select(u => u.Col).ToHashSet();
        var freeBench = new Queue<int>(Enumerable.Range(0,10).Where(col => !occupiedBench.Contains(col)));
        foreach (var piece in remaining)
        {
            if (piece.Row >= 0 && freeBench.Count == 0)
                throw new InvalidDataException("备战区没有足够空位");
            output.Add(new(-1,piece.Row < 0 ? piece.Col : freeBench.Dequeue(),piece.Name,piece.Elite,"",piece.Equipment));
        }
        var metrics = result.Candidates > 0 ? $" · 预计 {result.Estimate:0.#} 层 · 覆盖 {result.Fight:0.#} 分" : "";
        return (output.ToArray(), result.Score, $"{result.BattleNote}\n推荐叠层上限 {result.Score}{metrics}", result.BattleHint);
    }

    private async Task SuggestAsync(CurrentRoster live, Button compare, TextBlock info, Action<ReviewedUnit[]> ready)
    {
        CancelPlan();
        if (_simulator?.Catalog is not { } catalog || live.Units.Length == 0) return;
        if (_simulator.SessionMap is not { } map)
        {
            info.Text = "请在开局分析中确认地图，随后自动计算叠层";
            return;
        }
        if (live.Round < 1 || live.Units.Any(u => u.Elite == null))
        {
            info.Text = "回合或身份待同步，暂缓叠层计算";
            return;
        }
        using var source = planning = new CancellationTokenSource();
        try
        {
            ToolTip.SetTip(info, null);
            info.Text = "正在计算叠层 · 纳入场上和备战区";
            await Task.Delay(600, source.Token);
            var preference = priorityIndex == 0 ? null : PlacementPreview.Priorities[priorityIndex][..^2];
            var plan = await PlanAsync(catalog,map,live,LiveConditions,source.Token,preference,flexiblePlanning);
            if (source.IsCancellationRequested || _simulator.SessionMap != map ||
                Monitor.Snapshot().Roster is not { } latest || !live.Matches(latest)) return;
            ready(plan.Units);
            info.Text = plan.Summary;
            ToolTip.SetTip(info, plan.Detail);
            compare.IsVisible = true;
        }
        catch (OperationCanceledException) when (source.IsCancellationRequested) { }
        catch (Exception ex) { if (!source.IsCancellationRequested) info.Text = "叠层计算暂停 · " + ex.Message; }
        finally { if (planning == source) planning = null; }
    }
}
