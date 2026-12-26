namespace StrongholdAssistant.Desktop;

internal sealed record ReverseMove(string Op, int Slot, string Name = "", uint? Sale = null, uint? Discard = null, bool Hold = false,
    bool Receiver = false, uint? Item = null, uint? Target = null, string Gear = "", bool Terminal = false, int Row = -1, int Col = -1);

internal sealed partial class ReverseCycle
{
    private readonly HashSet<string>? selected;
    internal ReverseCycle(HashSet<string>? selected = null, bool mimic = false, TerminalGoal[]? goals = null)
    {
        this.selected = selected;
        this.mimic = mimic;
        this.goals = goals ?? [];
    }
    private bool UseSwire => !Planned(Swire) && (selected == null || selected.Contains("炎"));
    private readonly Queue<(uint Id, string Name)> sales = new();
    private HashSet<uint>? originalItems;
    private CurrentRoster? waitingCoins;
    private bool refreshedForCoins;
    internal bool Initialized { get; private set; }

    internal bool SavingCoin(CurrentRoster roster) =>
        Initialized && roster.Shop is { Gold: >= 3 } && ReverseSteps.Coins(roster) == 1 &&
        roster.UpgradedCoins == 0 && Copies(roster) == 1 &&
        roster.Units.Any(u => u.Name == Swire && retained.Contains(u.Instance));
    internal void WaitForCoins(CurrentRoster roster) => waitingCoins = roster;

    private static bool LayerReward(string name) => name is "谢拉格不融冰" or "战栗维式重锤" or
        "坚固维式重锤" or "加速维式重锤" or "灼燃维式重锤" or "电流维式重锤";

    private const string Swire = ReverseSteps.Name;
    private static readonly string[] Income = [Swire, "逻各斯", "黍", Greyy];
    private readonly HashSet<uint> retained = new();
    private static int Priority(string name) => Array.IndexOf(Income, name);
    private static ReverseMove Release(CurrentPiece unit) => new("sell", unit.Col, unit.Name, unit.Instance);

    private ReverseMove Trade(CurrentRoster roster, LiveShop shop, LiveBond[] bonds, OperatorData[] candidates)
    {
        bool vision = (!Planned("黍") || !Planned("逻各斯")) && (selected == null || selected.Contains("远见")) && bonds.Any(b => b.Name == "远见" && b.Stacks < 999);
        bool needBadges = candidates.Any(o => o.Name == Greyy);
        bool Accumulate(string name) => name == Swire && UseSwire || name == Greyy && needBadges || vision && name is "逻各斯" or "黍";
        bool waitingBadge = recipient == null && roster.Loose?.Contains(Badge) == true;
        var bench = roster.Units.Where(u => u.Row < 0).ToArray();
        int free = 10 - bench.Length;
        var holdings = bench.Where(u => u.Instance != 0 && u.Elite == false && u.Equipment.Length == 0 &&
                !Planned(u.Name) && Priority(u.Name) >= 0 && (Accumulate(u.Name) || retained.Contains(u.Instance)))
            .OrderBy(u => Copies(roster, u.Name)).ThenByDescending(u => Priority(u.Name)).ToArray();
        // Sell off our outstanding income cards when the last purchase reaches the cap.
        if (holdings.FirstOrDefault(u => !Accumulate(u.Name)) is { } finished) return Release(finished);
        var weakest = holdings.FirstOrDefault();
        if (free <= 0) return weakest != null ? Release(weakest) : throw new InvalidOperationException("备战区已满");
        bool assisted = mimic && ReadyMimic(roster) != null;
        bool canPair = free + holdings.Length >= 3;
        bool CompleteGreyy(ShopOffer o) => o.Name == Greyy && Copies(roster, Greyy) == 2;
        var offers = shop.Offers.Where(o => !o.Item && !Planned(o.Name) && o.Price <= shop.Gold &&
                (o.Name == Swire && UseSwire || candidates.Any(c => c.Name == o.Name) &&
                (shop.Gold >= 10 || CompleteGreyy(o) || o.Name != Greyy && Accumulate(o.Name)) &&
                !(o.Name == Greyy && waitingBadge && !CompleteGreyy(o)) &&
                !roster.Units.Any(u => u.Instance == recipient && u.Name == o.Name)))
            .OrderByDescending(o => Accumulate(o.Name) ? Copies(roster, o.Name) : -1)
            .ThenBy(o => Priority(o.Name));
        foreach (var offer in offers)
        {
            bool hold = Accumulate(offer.Name) && (canPair || assisted && CanMimic(offer.Name, bonds));
            int copies = Copies(roster, offer.Name);
            bool protectedCopy = roster.Units.Any(u => u.Name == offer.Name && u.Elite == false &&
                (u.Row >= 0 || u.Equipment.Length != 0));
            if (protectedCopy) hold = false;
            if (copies >= 2)
            {
                // A merge frees the two originals before the elite and reward arrive.
                if (!hold) continue;
            }
            else if (free == 1)
            {
                // Rank the projected hand. Trade releases its weakest eligible copy after receipt.
                bool improves = holdings.Any(u => u.Name != offer.Name &&
                    (Copies(roster, u.Name) < copies + 1 ||
                     Copies(roster, u.Name) == copies + 1 && Priority(u.Name) > Priority(offer.Name)));
                hold = hold && (improves || copies == 1 && assisted && CanMimic(offer.Name, bonds));
            }
            return new("buy", offer.Slot, offer.Name, Hold: hold);
        }
        if (shop.Gold < 3 && weakest != null) return Release(weakest);
        if (shop.Gold < (vision ? 2 : 3)) throw new InvalidOperationException("资金不足，无法购买收益干员");
        if (!UseSwire && shop.Gold < 10 && !(vision && candidates.Any(o => o.Name is "逻各斯" or "黍")))
            throw new InvalidOperationException("低于 10 金且所选盟约无收益干员，请勾选炎或先赚钱");
        return new("refresh", 0);
    }

    internal static OperatorData[] Candidates(OperatorData[] operators, LiveBond[] bonds, LiveBans? bans, HashSet<string>? selected = null, bool greyy = false)
    {
        var capped = bonds.Where(b => b.Stacks >= 999).Select(b => b.Name).ToHashSet();
        var targets = selected == null ? bonds : bonds.Where(b => selected.Contains(b.Name)).ToArray();
        bool needBadges = bonds.Length == 0 || operators.Any(o => Allowed(o, bans) && CanReceive(o) && Gain(o, targets, 3) > 0);
        bool Included(OperatorData o) => selected == null || o.Bonds.Any(selected.Contains);
        bool skipAosta = bonds.Any(b => b.Name == "奇迹" && b.Stacks > 328);
        return operators.Where(o => Allowed(o, bans) && !(skipAosta && o.Name == "奥斯塔") &&
            (o.Name == Greyy ? greyy && needBadges :
            o.GainBonds is { } gains && (gains.Length == 0 ? Included(o) :
                gains.Any(b => !capped.Contains(b) && (selected == null || selected.Contains(b)))))).ToArray();
    }

    private static bool Allowed(OperatorData op, LiveBans? bans)
    {
        if (bans == null) return true;
        if (bans.Exclusions is { } groups) return !groups.Values.Any(names => names.Contains(op.Name));
        var required = op.Main.Length > 0 ? op.Main : op.Sub;
        return required.Length == 0 || !required.All(bans.Names.Contains);
    }

    internal static int Copies(CurrentRoster roster, string name = Swire) =>
        roster.Units.Count(u => u.Name == name && u.Elite == false);

    internal ReverseMove Next(CurrentRoster roster, LiveBond[] bonds, OperatorData[] candidates, OperatorData[]? catalog = null, LiveBans? bans = null)
    {
        var shop = ReverseSteps.RequireEconomy(roster, bonds);
        residents ??= roster.Units.Where(u => u.Row < 0 && u.Elite != null && u.Name != Swire &&
                (Priority(u.Name) < 0 || u.Elite == true || u.Equipment.Length > 0))
            .Select(u => u.Instance).ToHashSet();
        originalItems ??= (roster.EquipmentIds ?? []).ToHashSet();
        if (shop.Rewards is { } choices)
        {
            var choice = choices.Where(o => !o.Item && o.Name is not ("缪尔赛思" or "缪尔赛斯" or "待确认")
                    && Copies(roster, o.Name) < 2)
                .OrderBy(o => Planned(o.Name)).ThenBy(o => o.Name == Greyy)
                .ThenBy(o => roster.Units.Any(u => u.Name == o.Name)).FirstOrDefault()
                ?? throw new InvalidOperationException("没有可单独领取的奖励干员，请手动选择");
            return new("reward", choice.Slot, choice.Name,
                Terminal: Planned(choice.Name) && Missing(goals, roster)[choice.Name] > 0);
        }
        if (!Initialized && goals.Length == 0 && selected != null && selected.All(name => bonds.Any(b => b.Name == name && b.Stacks >= 999)))
            return new("done", 0);
        // Preserve pre-existing items (including worn and overflow gear) and never discard by tier alone.
        var drop = roster.LoosePositions?.FirstOrDefault(p => p.Instance != 0 && !originalItems.Contains(p.Instance)
            && LayerReward(p.Name) && roster.EquipmentIds?.Contains(p.Instance) == true);
        if (drop != null) return new("discard", drop.Col, drop.Name, Discard: drop.Instance);

        if (waitingCoins != null && (ReverseSteps.Coins(waitingCoins) != ReverseSteps.Coins(roster) ||
            !(waitingCoins.LoosePositions ?? []).SequenceEqual(roster.LoosePositions ?? [])))
            waitingCoins = null;
        bool needRecipient = ReverseSteps.Coins(roster) > 0 && !roster.Units.Any(u => ReverseSteps.Eligible("equip", u));
        if (ReverseSteps.Coins(roster) == 0) refreshedForCoins = false;
        else if (!needRecipient && waitingCoins == null && !SavingCoin(roster))
            return new("equip", ReverseSteps.Slot("equip", roster));
        if (sales.TryPeek(out var sale))
        {
            var unit = roster.Units.SingleOrDefault(u => u.Instance == sale.Id && u.Name == sale.Name)
                ?? throw new InvalidOperationException("待售干员已变化，已停止");
            return new("sell", unit.Col, unit.Name, unit.Instance);
        }
        if (needRecipient)
        {
            // Keep the new Swire for the first pair. Only starting copies belong to cleanup.
            if (!UseSwire) throw new InvalidOperationException("没有空装备栏，请先腾出装备栏或勾选炎");
            if (!Initialized && roster.Units.FirstOrDefault(u => u.Name == Swire) is { } full) return Release(full);
            if (shop.Gold < 3) throw new InvalidOperationException("没有空装备栏且不足 3 金，请先腾出装备栏");
            if (roster.Units.Count(u => u.Row < 0) >= 10)
                throw new InvalidOperationException("备战区已满，无法购买诗怀雅来使用盟约之币");
            var offer = shop.Offers.FirstOrDefault(o => !o.Item && o.Name == Swire && o.Price <= shop.Gold);
            return offer == null ? new("refresh", 0) : new("buy", offer.Slot, Swire, Hold: true);
        }
        if (waitingCoins != null)
        {
            if (refreshedForCoins) throw new InvalidOperationException("同步后仍未定位盟约之币，请检查装备区是否已满");
            return new("refresh", 0);
        }
        if (PlanMimic(roster, shop, bonds) is { } assist) return assist;
        if (goals.Length > 0 && Deploy(roster, catalog ?? []) is { } deploy) return deploy;
        if (!Initialized)
        {
            // Clear every starting copy, including deployed, geared and elite units.
            if (UseSwire && roster.Units.FirstOrDefault(u => u.Name == Swire && !retained.Contains(u.Instance)) is { } existing)
                return Release(existing);
            Initialized = true;
        }
        var targets = selected == null ? bonds : bonds.Where(b => selected.Contains(b.Name)).ToArray();
        var allocation = Allocate(roster, targets, catalog ?? [], bans, bonds.Any(b => b.Name == "奇迹" && b.Stacks > 328));
        if (allocation is { Op: "discard" or "give" }) return allocation;
        if (Collect(roster, shop, bonds) is { } purchase) return purchase;
        if (allocation != null) return allocation;
        if (!Missing(goals, roster).Values.Any(n => n > 0) && selected != null && (selected.All(name => targets.Any(b => b.Name == name && b.Stacks >= 999)) ||
            candidates.Length == 0 && !UseSwire))
            return new("done", 0);
        return Trade(roster, shop, bonds, candidates);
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
        if (move.Op == "deploy")
            return after.Units.Any(u => u.Instance == move.Target && u.Name == move.Name && u.Row == move.Row && u.Col == move.Col);
        if (move.Op == "buy" && move.Gear == Mimic)
            return !shop.Offers.Any(o => o.Slot == move.Slot && o.Name == Mimic) &&
                ReadyMimic(after) is { } received && before.EquipmentIds?.Contains(received.Instance) != true;
        if (move.Op == "give")
        {
            if (move.Gear != Mimic) return Given(move, before, after);
            // Both the exact item and the original pair must disappear before processing rewards.
            if (move.Item is not uint item || after.EquipmentIds == null || after.EquipmentIds.Contains(item) ||
                !before.Units.Any(u => u.Instance == move.Target && u.Name == move.Name && u.Elite == false) ||
                Copies(before, move.Name) != 2 || Copies(after, move.Name) != 0) return false;
        }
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
            if (sales.TryPeek(out var sale) && sale.Id == move.Sale) sales.Dequeue();
            if (move.Sale == recipient) recipient = null;
            retained.Remove(move.Sale!.Value);
            return true;
        }
        bool reward = move.Op == "reward";
        bool merge = move.Hold && Copies(before, move.Name) >= 2;
        if (reward && shop.Rewards != null || merge && shop.Rewards == null) return false;
        if (!reward && !merge && shop.Offers.Any(o => o.Slot == move.Slot && o.Name == move.Name)) return false;
        var added = after.Units.Where(u => u.Instance != 0 && u.Name == move.Name && u.Elite == merge &&
            !before.Units.Any(b => b.Instance == u.Instance && b.Elite == u.Elite)).ToArray();
        if (added.Length != 1) return false;
        retained.RemoveWhere(id => !after.Units.Any(u => u.Instance == id));
        if (move.Terminal) return true;
        if (move.Receiver) recipient = added[0].Instance;
        else if (!move.Hold || merge) sales.Enqueue((added[0].Instance, move.Name));
        else retained.Add(added[0].Instance);
        return true;
    }
}
