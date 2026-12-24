namespace StrongholdAssistant.Desktop;

internal sealed record ReverseMove(string Op, int Slot, string Name = "", uint? Sale = null, uint? Discard = null);

internal sealed class ReverseCycle
{
    private readonly Queue<(uint Id, string Name)> sales = new();
    private HashSet<uint>? originalItems;
    private CurrentRoster? waitingCoins;
    private bool refreshedForCoins;
    internal void WaitForCoins(CurrentRoster roster) => waitingCoins = roster;

    private static bool LayerReward(string name) => name is "谢拉格不融冰" or "战栗维式重锤" or
        "坚固维式重锤" or "加速维式重锤" or "灼燃维式重锤" or "电流维式重锤";

    private const string Swire = ReverseSteps.Name;

    internal static OperatorData[] Candidates(OperatorData[] operators, LiveBond[] bonds, LiveBans? bans)
    {
        var capped = bonds.Where(b => b.Stacks >= 999).Select(b => b.Name).ToHashSet();
        bool Allowed(OperatorData op)
        {
            if (bans == null) return true;
            if (bans.Exclusions is { } groups) return !groups.Values.Any(names => names.Contains(op.Name));
            var required = op.Main.Length > 0 ? op.Main : op.Sub;
            return required.Length == 0 || !required.All(bans.Names.Contains);
        }
        return operators.Where(o => o.GainBonds is { } gains &&
            (gains.Length == 0 || !gains.All(capped.Contains)) && Allowed(o)).ToArray();
    }

    internal static int Copies(CurrentRoster roster, string name = Swire) =>
        roster.Units.Count(u => u.Name == name && u.Elite == false);

    internal ReverseMove Next(CurrentRoster roster, LiveBond[] bonds, OperatorData[] candidates)
    {
        var shop = ReverseSteps.RequireEconomy(roster, bonds);
        originalItems ??= (roster.EquipmentIds ?? []).ToHashSet();
        if (shop.Rewards is { } choices)
        {
            var choice = choices.Where(o => !o.Item && o.Name is not ("缪尔赛思" or "缪尔赛斯" or "待确认")
                    && Copies(roster, o.Name) < 2)
                .OrderBy(o => roster.Units.Any(u => u.Name == o.Name)).FirstOrDefault()
                ?? throw new InvalidOperationException("没有可单独领取的奖励干员，请手动选择");
            return new("reward", choice.Slot, choice.Name);
        }
        // Preserve pre-existing items (including worn and overflow gear) and never discard by tier alone.
        var drop = roster.LoosePositions?.FirstOrDefault(p => p.Instance != 0 && !originalItems.Contains(p.Instance)
            && LayerReward(p.Name) && roster.EquipmentIds?.Contains(p.Instance) == true);
        if (drop != null) return new("discard", drop.Col, drop.Name, Discard: drop.Instance);

        if (waitingCoins != null && (ReverseSteps.Coins(waitingCoins) != ReverseSteps.Coins(roster) ||
            !(waitingCoins.LoosePositions ?? []).SequenceEqual(roster.LoosePositions ?? [])))
            waitingCoins = null;
        if (ReverseSteps.Coins(roster) == 0) refreshedForCoins = false;
        else if (waitingCoins == null) return new("equip", ReverseSteps.Slot("equip", roster));
        if (sales.TryPeek(out var sale))
        {
            var unit = roster.Units.SingleOrDefault(u => u.Instance == sale.Id && u.Name == sale.Name)
                ?? throw new InvalidOperationException("待售干员已变化，已停止");
            return new("sell", unit.Col, unit.Name, unit.Instance);
        }
        if (waitingCoins != null)
        {
            if (refreshedForCoins) throw new InvalidOperationException("同步后仍未定位盟约之币，请检查装备区是否已满");
            return new("refresh", 0);
        }
        if (roster.Units.Count(u => u.Row < 0) >= 10) throw new InvalidOperationException("备战区已满");
        if (shop.Gold < 3) throw new InvalidOperationException("金币不足 3，无法购买诗怀雅");
        var offer = shop.Offers.Where(o => !o.Item && o.Price <= shop.Gold)
            .OrderByDescending(o => o.Name == Swire)
            .FirstOrDefault(o => o.Name == Swire || shop.Gold >= 10 && Copies(roster, o.Name) < 2 &&
                candidates.Any(c => c.Name == o.Name));
        return offer == null ? new("refresh", 0) : new("buy", offer.Slot, offer.Name);
    }

    internal void Refreshed()
    {
        if (waitingCoins == null) return;
        refreshedForCoins = true;
        waitingCoins = null;
    }

    // Only queue a sale after the listener identifies the acquired piece, including merges that reuse an ID.
    internal bool Accept(ReverseMove move, CurrentRoster before, CurrentRoster after)
    {
        if (before.Session != after.Session || before.Round != after.Round ||
            before.Shop is not { } old || after.Shop is not { } shop) return false;
        if (move.Op == "discard")
            return move.Discard is uint id && before.LoosePositions?.Any(p => p.Instance == id && p.Name == move.Name) == true &&
                after.EquipmentIds is { } ids && !ids.Contains(id);
        if (move.Op == "equip")
        {
            if (!ReverseSteps.Confirmed("equip", before, after)) return false;
            refreshedForCoins = false;
            return true;
        }
        if (move.Op == "sell")
        {
            if (after.Units.Any(u => u.Instance == move.Sale) || shop.Gold <= old.Gold) return false;
            sales.Dequeue();
            return true;
        }
        bool reward = move.Op == "reward";
        bool swire = !reward && move.Name == Swire;
        bool merge = swire && Copies(before) >= 2;
        if (reward && shop.Rewards != null || merge && shop.Rewards == null) return false;
        if (!reward && !merge && shop.Offers.Any(o => o.Slot == move.Slot && o.Name == move.Name)) return false;
        var added = after.Units.Where(u => u.Instance != 0 && u.Name == move.Name && u.Elite == merge &&
            !before.Units.Any(b => b.Instance == u.Instance && b.Elite == u.Elite)).ToArray();
        if (added.Length != 1) return false;
        if (!swire || merge) sales.Enqueue((added[0].Instance, move.Name));
        return true;
    }
}
