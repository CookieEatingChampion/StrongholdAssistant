namespace StrongholdAssistant.Desktop;

internal sealed record ShopOffer(int Slot, string Name, bool Item, int Price, bool Locked);
internal sealed record LiveShop(int Gold, int Level, int? Upgrade, ShopOffer[] Offers, int? FreeRefreshes = null, ShopOffer[]? Rewards = null)
{
    internal bool Frozen => Offers.Length>0 && Offers.All(o=>o.Locked);
    internal bool SameStock(LiveShop? other) => other!=null && Matches(other with {
        Offers=other.Offers.Select(o=>o with {Locked=Offers.FirstOrDefault(a=>a.Slot==o.Slot)?.Locked??false}).ToArray() });
    internal bool Matches(LiveShop? other) => other != null && Gold == other.Gold && Level == other.Level &&
        Upgrade == other.Upgrade && FreeRefreshes == other.FreeRefreshes && Offers.SequenceEqual(other.Offers) &&
        (Rewards ?? []).SequenceEqual(other.Rewards ?? []);
}

internal sealed record LoosePosition(int Col, string Name, uint Instance = 0, bool Upgraded = false);

internal sealed record EnemyBatch(string Id, int Index, int Count);

internal sealed record CurrentRoster(long Time, int Round, CurrentPiece[] Units, long Session = 0, LiveShop? Shop = null, string[]? Loose = null, LoosePosition[]? LoosePositions = null, uint[]? EquipmentIds = null, int UpgradedCoins = 0, EnemyBatch[]? Wave = null)
{
    internal string Turn => Round > 0 ? $"第 {Round} 回合" : "回合待同步";

    internal bool Matches(CurrentRoster next) =>
        UpgradedCoins == next.UpgradedCoins && (Wave ?? []).SequenceEqual(next.Wave ?? []) &&
        (EquipmentIds ?? []).SequenceEqual(next.EquipmentIds ?? []) &&
        (LoosePositions ?? []).SequenceEqual(next.LoosePositions ?? []) &&
        (Loose ?? []).SequenceEqual(next.Loose ?? []) && Session == next.Session && Round == next.Round && Shop?.Level == next.Shop?.Level && Units.Length == next.Units.Length &&
        Units.Zip(next.Units).All(pair =>
            pair.First.GearIds.SequenceEqual(pair.Second.GearIds) &&
            pair.First with { Equipment = pair.Second.Equipment, GearIds = pair.Second.GearIds } == pair.Second &&
            pair.First.Equipment.SequenceEqual(pair.Second.Equipment));

    internal bool SameAdvice(CurrentRoster next) => Matches(next) &&
        (Shop == null ? next.Shop == null : Shop.Matches(next.Shop));

    internal SceneReview Review()
    {
        var board = Units.Count(u => u.Row >= 0);
        var time = DateTimeOffset.FromUnixTimeMilliseconds(Time).ToLocalTime();
        return new($"当前阵容 · {Turn} · 场上 {board} 人 · 备战 {Units.Length - board} 人",
            $"本机读取 · {time:HH:mm:ss}",
            true, 0, 0, 1, false,
            Units.OrderBy(u => u.Row).ThenBy(u => u.Col).Select(u => new SceneSpot(
                u.Row, u.Col, 0, 0, 0, 0, 0, 0, u.Name, u.Elite, [], "live", u.Direction, u.Equipment)).ToArray(), []);
    }
}

internal sealed record CurrentPiece(int Row, int Col, string Name, bool? Elite, string Direction, string[] Equipment, uint Instance = 0, int GearMask = 0)
{
    [System.Text.Json.Serialization.JsonIgnore]
    internal uint[] GearIds { get; init; } = [];
}
