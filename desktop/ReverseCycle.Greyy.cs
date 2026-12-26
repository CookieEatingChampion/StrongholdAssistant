namespace StrongholdAssistant.Desktop;

internal sealed partial class ReverseCycle
{
    internal const string Greyy = "承曦格雷伊";
    internal const string Badge = "随身身份牌";
    internal const string Gloves = "灵巧涡轮手套";
    internal const string Scope = "精准狙击镜";
    private HashSet<uint>? residents;
    private uint? recipient;
    private static bool KeepGear(string name) => name is Gloves or Scope;
    private static bool Stackable(LiveBond bond) => bond.Stacks < 999 &&
        bond.Name is not ("独行" or "调和" or "协防干员" or "绝技");

    private static int Gain(OperatorData op, LiveBond[] bonds, int amount) =>
        bonds.Where(b => Stackable(b) && op.Bonds.Contains(b.Name)).Sum(b => Math.Min(amount, 999 - b.Stacks));

    private static bool CanReceive(OperatorData op) => Priority(op.Name) < 0 &&
        !op.Trait.Contains("「获得时」获得一件") && op.Name is not ("缪尔赛思" or "缪尔赛斯");

    private static ReverseMove Give(LoosePosition item, CurrentPiece target) =>
        new("give", target.Col, target.Name, Item: item.Instance, Target: target.Instance, Gear: item.Name);

    private ReverseMove? Allocate(CurrentRoster roster, LiveBond[] bonds, OperatorData[] catalog, LiveBans? bans, bool skipAosta)
    {
        if (catalog.Length == 0) return null;
        var loose = roster.LoosePositions ?? [];
        OperatorData? Data(string name) => catalog.FirstOrDefault(o => o.Name == name);
        foreach (var accessory in loose.Where(i => KeepGear(i.Name)))
        {
            var resident = roster.Units.Where(u => u.Row < 0 && residents!.Contains(u.Instance) &&
                    u.Equipment.Length < 2 && !u.Equipment.Contains(accessory.Name))
                .OrderByDescending(u => Data(u.Name)?.Bonds.Any(b => b is "投资人" or "远见" or "奇迹") == true)
                .ThenBy(u => u.Equipment.Length).ThenBy(u => u.Col).FirstOrDefault();
            if (resident != null) return Give(accessory, resident);
            if (accessory.Instance != 0 && originalItems?.Contains(accessory.Instance) == false &&
                roster.EquipmentIds?.Contains(accessory.Instance) == true &&
                !roster.Units.Any(u => u.Row < 0 && residents!.Contains(u.Instance) && u.Equipment.Length < 2))
                return new("discard", accessory.Col, accessory.Name, Discard: accessory.Instance);
        }

        var badge = loose.FirstOrDefault(i => i.Name == Badge);
        if (recipient is uint id)
        {
            var unit = roster.Units.SingleOrDefault(u => u.Instance == id && u.Row < 0)
                ?? throw new InvalidOperationException("身份牌目标已离开备战区，已停止");
            if (Data(unit.Name) is not { } op || Gain(op, bonds, 3) == 0) return Release(unit);
            return badge == null ? null : Give(badge, unit);
        }
        if (badge == null || roster.Shop!.Gold < 10) return null;
        var offers = roster.Shop.Offers.Where(o => !o.Item && !Planned(o.Name) && !(skipAosta && o.Name == "奥斯塔") && o.Price <= roster.Shop.Gold &&
                !roster.Units.Any(u => u.Name == o.Name))
            .Select(o => (Offer: o, Data: Data(o.Name)))
            .Where(x => x.Data != null && Allowed(x.Data, bans) && CanReceive(x.Data))
            .Select(x => (x.Offer, Value: Gain(x.Data!, bonds, badge.Upgraded ? 6 : 3)))
            .Where(x => x.Value > 0)
            .OrderByDescending(x => x.Value / (double)Math.Max(1, x.Offer.Price))
            .ThenByDescending(x => x.Value).ThenBy(x => x.Offer.Price);
        if (offers.FirstOrDefault().Offer is not { } best) return null;
        var bench = roster.Units.Where(u => u.Row < 0).ToArray();
        if (bench.Length >= 9)
        {
            var spare = bench.Where(u => retained.Contains(u.Instance) && u.Equipment.Length == 0)
                .OrderBy(u => Copies(roster, u.Name)).ThenByDescending(u => Priority(u.Name)).FirstOrDefault();
            return spare == null ? null : Release(spare);
        }
        return new("buy", best.Slot, best.Name, Receiver: true);
    }

    private static bool Given(ReverseMove move, CurrentRoster before, CurrentRoster after)
    {
        var target = after.Units.SingleOrDefault(u => u.Instance == move.Target && u.Name == move.Name);
        if (target == null || before.LoosePositions?.Any(i => i.Instance == move.Item && i.Name == move.Gear) != true ||
            after.LoosePositions == null || after.EquipmentIds == null) return false;
        // A triple can yield several identical badges. Confirm one of those instances was consumed.
        var copies = before.LoosePositions.Where(i => i.Name == move.Gear).Select(i => i.Instance);
        if (move.Gear == Badge) return copies.Any(id => !after.EquipmentIds.Contains(id));
        if (!copies.Any(id => !after.LoosePositions.Any(p => p.Instance == id))) return false;
        var old = before.Units.Single(u => u.Instance == move.Target);
        return target.Equipment.Contains(move.Gear) && old.Equipment.Where(KeepGear).All(target.Equipment.Contains);
    }
}
