namespace StrongholdAssistant.Desktop;

internal sealed record TerminalGoal(string Name, int Preferred = -1);

internal sealed partial class ReverseCycle
{
    internal const string Mimic = "拟态物质";
    internal static readonly string[] TargetBonds =
        ["卡西米尔", "叙拉古", "炎", "维多利亚", "莱塔尼亚", "谢拉格", "奥术", "灵巧", "精准", "远见"];

    private readonly TerminalGoal[] goals;
    private readonly bool mimic;
    internal MapData? Map { get; set; }
    private bool Planned(string name) => goals.Any(g => g.Name == name);

    internal static Dictionary<string, int> Missing(TerminalGoal[] plan, CurrentRoster roster) =>
        plan.GroupBy(g => g.Name).ToDictionary(g => g.Key, g => Math.Max(0, 3 * g.Count() -
            roster.Units.Where(u => u.Name == g.Key).Sum(u => u.Elite == true ? 3 : 1)));

    private ReverseMove? Deploy(CurrentRoster roster, OperatorData[] catalog)
    {
        if (Map is not { Columns: > 0 } map || roster.Units.Count(u => u.Row >= 0) is 0 or >= 8) return null;
        var occupied = roster.Units.Where(u => u.Row >= 0).Select(u => u.Row * map.Columns + u.Col).ToHashSet();
        foreach (var group in goals.GroupBy(g => g.Name))
        {
            var fielded = roster.Units.Count(u => u.Row >= 0 && u.Name == group.Key);
            if (fielded >= group.Count()) continue;
            var piece = roster.Units.Where(u => u.Row < 0 && u.Name == group.Key && u.Instance != 0 && u.Elite != null)
                .OrderByDescending(u => u.Elite).FirstOrDefault();
            if (piece == null || catalog.FirstOrDefault(o => o.Name == piece.Name) is not { } op) continue;
            int index = Enumerable.Range(0, map.Tiles.Length)
                .Where(i => i / map.Columns < 4 && i % map.Columns is >= 1 and <= 7 && !occupied.Contains(i) &&
                    map.Tiles[i].Deployable && !(op.Melee && map.Tiles[i].High))
                .OrderByDescending(i => group.Any(g => g.Preferred == i))
                .ThenBy(i => goals.Any(g => g.Preferred == i))
                .ThenBy(i => Math.Abs(i % map.Columns - 4))
                .FirstOrDefault(-1);
            if (index >= 0) return new("deploy", piece.Col, piece.Name, Target: piece.Instance,
                Row: index / map.Columns, Col: index % map.Columns);
        }
        return null;
    }

    private ReverseMove? Collect(CurrentRoster roster, LiveShop shop, LiveBond[] bonds)
    {
        int free = 10 - roster.Units.Count(u => u.Row < 0);
        if (goals.Length > 0 && free > 0)
        {
            var missing = Missing(goals, roster);
            bool income(string name) => name == Swire || name is "逻各斯" or "黍" &&
                bonds.Any(b => b.Name == "远见" && b.Stacks < 999);
            var offer = shop.Offers.Where(o => !o.Item && o.Price <= shop.Gold && missing.GetValueOrDefault(o.Name) > 0 &&
                    (shop.Gold >= 10 || income(o.Name)) && (free > 1 || Copies(roster, o.Name) >= 2))
                .OrderByDescending(o => Copies(roster, o.Name)).FirstOrDefault();
            if (offer != null) return new("buy", offer.Slot, offer.Name, Hold: true, Terminal: true);
        }
        if (mimic && shop.Gold >= 10 && shop.Offers.FirstOrDefault(o => o.Item && o.Name == Mimic && o.Price <= shop.Gold) is { } item)
            return new("buy", item.Slot, item.Name, Gear: Mimic);
        return null;
    }
}
