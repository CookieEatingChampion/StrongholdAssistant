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

    internal sealed record LivePlan(ReviewedUnit[] Units, int? Score, string Summary, string? Detail,
        string Title, string[] Steps, LivePlan[] Options, CurrentPiece[][]? Frames = null, ShellCell[]? Threats = null, string? DefenseWarning = null);

    internal Func<CurrentRoster,bool>? CoachOwnsBoard;

    internal static async Task<LivePlan> PlanAsync(
        GameCatalog catalog, MapData map, CurrentRoster live, RoundContext conditions, CancellationToken token, string? priority = null, bool flexible = true, LiveBond[]? coachBonds = null, object? intent = null)
    {
        var units = new List<PlacementData>();
        var sources = new Dictionary<(int,int), CurrentPiece>();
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
            sources.Add((row,col),piece);
            units.Add(new(op.Id,row,col,bench,index,piece.Elite.Value,piece.Direction,piece.Equipment,null));
        }
        int fielded = units.Count(u => !u.Bench);
        if (units.Count == 0 || fielded > 9) throw new InvalidDataException("请核对阵容人数");
        var result = await GameBridge.RunAsync<AlphaResponse>(new
        {
            action = "alphaPlacement", mode = "stack", priority, stage = map.Id, units, locked = false,
            context = conditions with { Turn = live.Round, Level = live.Shop?.Level ?? conditions.Level }, personnel = fielded == 9,
            coachRoster = coachBonds == null ? null : live.Units, coachBonds,
            intent, seconds = coachBonds==null?10:1, compareModel = false, liveWave = live.Wave ?? [], flexible
        }, 80, token, coachBonds!=null);
        if (!string.IsNullOrEmpty(result.Error)) throw new InvalidDataException(result.Error);
        return Decode(result) with { Options = (result.Options ?? []).Select(Decode).ToArray() };

        LivePlan Decode(AlphaResponse result)
        {
            var origins = new Dictionary<(int,int),CurrentPiece>(sources);
            var target = new HashSet<(int,int)>();
            var output = new List<ReviewedUnit>();
            foreach (var move in result.Moves)
            {
                if (!origins.Remove((move.FromRow,move.FromCol),out var piece) ||
                    !cells.TryGetValue((move.Row,move.Col),out var dest) || !dest.t.Deployable ||
                    !target.Add((move.Row,move.Col))) throw new InvalidDataException("建议与地图不匹配");
                output.Add(new(dest.i / map.Columns,dest.i % map.Columns,piece.Name,piece.Elite,move.Direction,piece.Equipment));
            }
            foreach (var slot in result.Reserve ?? [])
            {
                if (slot.Slot is < 0 or >= 10 || !target.Add((-1,slot.Slot)) ||
                    !origins.Remove((slot.FromRow,slot.FromCol),out var piece))
                    throw new InvalidDataException("备战区不匹配");
                output.Add(new(-1,slot.Slot,piece.Name,piece.Elite,"",piece.Equipment));
            }
            if (origins.Count != 0 || result.Steps == null) throw new InvalidDataException("缺少移动方案");
            var metrics = result.Candidates > 0 ? $" · 预计 {result.Estimate:0.#} 层 · 覆盖 {result.Fight:0.#} 分" : "";
            var frames = new List<CurrentPiece[]>();
            var now = live.Units.ToArray();
            foreach (var step in result.Trace ?? [])
            {
                var i = Array.IndexOf(live.Units,sources[(step.FromRow,step.FromCol)]);
                var dest = step.Row < 0 ? (-1,step.Col) :
                    (cells[(step.Row,step.Col)].i / map.Columns,cells[(step.Row,step.Col)].i % map.Columns);
                int j = Array.FindIndex(now,u => (u.Row,u.Col)==dest);
                if (j>=0 && j!=i) now[j]=now[j] with { Row=now[i].Row,Col=now[i].Col };
                now[i]=now[i] with { Row=dest.Item1,Col=dest.Item2,Direction=step.Direction };
                frames.Add(now.ToArray());
            }
            if (frames.Count!=result.Steps.Length) throw new InvalidDataException("移动记录缺失");
            return new(output.ToArray(), result.Score, $"{result.BattleNote}\n推荐叠层上限 {result.Score}{metrics}", result.BattleHint,
                result.Strategy ?? "推荐", result.Steps, [], frames.ToArray(),result.Threats,result.DefenseWarning ?? "波次未知，防线待核对");
        }
    }

    private async Task SuggestAsync(CurrentRoster live, Button compare, TextBlock info, Action<LivePlan> ready)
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
            ready(plan);
            info.Text = plan.Summary;
            ToolTip.SetTip(info, plan.Detail);
            compare.IsVisible = true;
        }
        catch (OperationCanceledException) when (source.IsCancellationRequested) { }
        catch (Exception ex) { if (!source.IsCancellationRequested) info.Text = "叠层计算暂停 · " + ex.Message; }
        finally { if (planning == source) planning = null; }
    }
}
