namespace StrongholdAssistant.Desktop;

// Observe receipts, never count a suggestion as an executed action.
internal sealed class CoachHistory
{
    private CurrentRoster? previous;
    private readonly HashSet<uint> fielded = [], benched = [];
    private int steps, refreshes, buys, sells;
    private bool froze;
    internal bool InFormation { get; set; }

    internal object Observe(CurrentRoster live,object? intent=null)
    {
        var old = previous;
        previous = live;
        if (old == null || old.Session != live.Session || old.Round != live.Round)
        {
            fielded.Clear();
            benched.Clear();
            steps = refreshes = buys = sells = 0;
            froze = InFormation = false;
        }
        else if (!old.SameAdvice(live) && old.Shop is {} before && live.Shop is {} shop)
        {
            var sameStock = before.SameStock(shop) && old.Units.Length==live.Units.Length &&
                (old.LoosePositions ?? []).SequenceEqual(live.LoosePositions ?? []) &&
                (old.Loose ?? []).SequenceEqual(live.Loose ?? []) &&
                (old.Wave ?? []).SequenceEqual(live.Wave ?? []);
            foreach (var u in live.Units)
            {
                var prior = old.Units.FirstOrDefault(p => u.Instance!=0 && p.Instance==u.Instance);
                if (prior==null || prior.Name!=u.Name || prior.Elite!=u.Elite ||
                    !prior.GearIds.SequenceEqual(u.GearIds) || prior.GearMask!=u.GearMask || !prior.Equipment.SequenceEqual(u.Equipment))
                    sameStock=false;
                if (prior==null) continue;
                if (prior.Row<0 && u.Row>=0) fielded.Add(u.Instance);
                if (prior.Row>=0 && u.Row<0) benched.Add(u.Instance);
            }
            if (!sameStock)
            {
                InFormation=false;
                steps++;
                if (shop.Gold>before.Gold && old.Units.Any(u=>u.Instance!=0 &&
                    !live.Units.Any(v=>v.Instance==u.Instance))) sells++;
                if (shop.Level==before.Level && before.Offers.Any(o=>
                    !shop.Offers.Any(v=>v.Slot==o.Slot && v.Name==o.Name) &&
                    (o.Item ? (live.LoosePositions??[]).Any(g=>g.Name==o.Name && !(old.LoosePositions??[]).Contains(g))
                        : live.Units.Any(u=>u.Name==o.Name && u.Instance!=0 &&
                            !old.Units.Any(v=>v.Instance==u.Instance && v.Elite==u.Elite))))) buys++;
                if (shop.Offers.Length>=before.Offers.Length && shop.Level==before.Level &&
                    (shop.Gold==before.Gold-1 || shop.FreeRefreshes<before.FreeRefreshes) && before.Rewards is not {Length:>0} && !before.Offers.SequenceEqual(shop.Offers))
                    refreshes++;

            }
        }
        froze=live.Shop?.Frozen==true;
        return new { intent,steps,buys,refreshes,sells,froze,fielded=fielded.ToArray(),benched=benched.ToArray() };
    }
}
