namespace StrongholdAssistant.Desktop;

internal sealed partial class ReverseCycle
{
    private static readonly string[] MimicOrder = [Swire, "逻各斯", "黍"];

    private bool CanMimic(string name, LiveBond[] bonds)
    {
        if (!mimic || !MimicOrder.Contains(name)) return false;
        if (Planned(name)) return true;
        if (name == Swire) return UseSwire;
        return (selected == null || selected.Contains("远见")) &&
            bonds.Any(b => b.Name == "远见" && b.Stacks < 999);
    }

    private static LoosePosition? ReadyMimic(CurrentRoster roster) =>
        roster.LoosePositions?.FirstOrDefault(i => i.Name == Mimic && i.Instance != 0 &&
            roster.EquipmentIds?.Contains(i.Instance) == true);

    private ReverseMove? PlanMimic(CurrentRoster roster, LiveShop shop, LiveBond[] bonds)
    {
        if (!mimic) return null;
        var item = ReadyMimic(roster);
        var offer = shop.Offers.FirstOrDefault(o => o.Item && o.Name == Mimic && o.Price <= shop.Gold);
        int gearCount = Math.Max(roster.Loose?.Length ?? 0, roster.LoosePositions?.Length ?? 0);
        bool inStock = roster.Loose?.Contains(Mimic) == true || roster.LoosePositions?.Any(i => i.Name == Mimic) == true;
        bool canBuy = !inStock && gearCount < 5 && offer != null;
        if (item == null && !canBuy) return null;

        var pairs = MimicOrder.Where(n => CanMimic(n, bonds) && Copies(roster, n) == 2)
            .OrderByDescending(n => Planned(n) == (shop.Gold >= 10));
        foreach (var name in pairs)
        {
            var pair = roster.Units.Where(u => u.Name == name && u.Elite == false).ToArray();
            if (pair.Any(u => u.Instance == 0) || !Planned(name) &&
                pair.Any(u => u.Row >= 0 || u.Equipment.Length > 0)) continue;
            var target = pair.FirstOrDefault(u => u.Row < 0 && u.Equipment.Length < 2);
            if (target == null) continue;
            if (item != null)
                return Give(item, target) with { Hold = true, Terminal = Planned(name) };
            // Below the reserve only pay for an immediate income merge, never a spare.
            if (shop.Gold < 10 && (name == "黍" || Planned(name))) continue;
            // Prefer a natural third card when it costs no more than the item.
            if (shop.Offers.Any(o => !o.Item && o.Name == name && o.Price <= offer!.Price) &&
                roster.Units.Count(u => u.Row < 0) < 10 && (Initialized || name != Swire)) return null;
            return new("buy", offer!.Slot, Mimic, Gear: Mimic);
        }
        // Keep one spare at most. Preserve two equipment cells and the 10-gold floor.
        if (canBuy && gearCount <= 2 && shop.Gold - offer!.Price >= 10 && MimicOrder.Any(n => CanMimic(n, bonds)))
            return new("buy", offer.Slot, Mimic, Gear: Mimic);
        return null;
    }
}
