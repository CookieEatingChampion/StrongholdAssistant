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

    internal static async Task<(ReviewedUnit[] Units, int? Score)> PlanAsync(
        GameCatalog catalog, MapData map, CurrentRoster live, RoundContext conditions, CancellationToken token)
    {
        var units = new List<PlacementData>();
        var origins = new Dictionary<(int,int), CurrentPiece>();
        var cells = map.Tiles.Select((t,i) => (t,i)).ToDictionary(p => (p.t.Row,p.t.Col));
        foreach (var piece in live.Units.Where(u => u.Row >= 0))
        {
            int index = piece.Row * map.Columns + piece.Col;
            var tile = map.Tiles.ElementAtOrDefault(index);
            var op = catalog.Operators.FirstOrDefault(o => o.Name == piece.Name);
            if (tile == null || !tile.Deployable || op == null || piece.Elite == null ||
                piece.Equipment.Any(name => !catalog.Equipment.Any(e => e.Name == name)))
                throw new InvalidDataException("请核对地图、干员身份和装备后再计算");
            origins.Add((tile.Row,tile.Col),piece);
            units.Add(new(op.Id,tile.Row,tile.Col,false,index,piece.Elite.Value,piece.Direction,piece.Equipment,null));
        }
        if (units.Count is < 1 or > 9) throw new InvalidDataException("请核对场上人数");
        var result = await GameBridge.RunAsync<AlphaResponse>(new
        {
            action = "alphaPlacement", mode = "stack", stage = map.Id, units, locked = true,
            context = conditions with { Turn = live.Round }, personnel = units.Count == 9,
            seconds = 1, compareModel = false, wave = "05"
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
        if (origins.Count != 0) throw new InvalidDataException("未能保留全部上场干员");
        output.AddRange(live.Units.Where(u => u.Row < 0).Select(u =>
            new ReviewedUnit(u.Row,u.Col,u.Name,u.Elite,u.Direction,u.Equipment)));
        return (output.ToArray(),result.Score);
    }

    private async Task SuggestAsync(CurrentRoster live, Button compare, TextBlock info, Action<ReviewedUnit[]> ready)
    {
        CancelPlan();
        if (_simulator?.Catalog is not { } catalog || !live.Units.Any(u => u.Row >= 0)) return;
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
            info.Text = "正在计算叠层 · 保持上场人员";
            await Task.Delay(600, source.Token);
            var plan = await PlanAsync(catalog,map,live,_simulator.Conditions,source.Token);
            if (source.IsCancellationRequested || _simulator.SessionMap != map ||
                Monitor.Snapshot().Roster is not { } latest || !live.Matches(latest)) return;
            ready(plan.Units);
            info.Text = $"推荐叠层上限 {plan.Score} · 固定上场人员 · 波次 05 示例";
            compare.IsVisible = true;
        }
        catch (OperationCanceledException) when (source.IsCancellationRequested) { }
        catch (Exception ex) { if (!source.IsCancellationRequested) info.Text = "叠层计算暂停 · " + ex.Message; }
        finally { if (planning == source) planning = null; }
    }
}
