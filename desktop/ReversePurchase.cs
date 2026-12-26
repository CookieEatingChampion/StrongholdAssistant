namespace StrongholdAssistant.Desktop;

// One purchase owns the original slot until it is confirmed or abandoned.
// A partial receipt permanently disarms extra input, even if a stale snapshot returns.
internal sealed class ReversePurchase(CurrentRoster before, string op, int slot, string name, long sent)
{
    private int retries;
    private long next = sent + 200;
    private bool blocked;
    internal long Deadline { get; private set; } = sent + 2500;

    internal int Due(CurrentRoster? current, long now)
    {
        if (blocked || retries >= 2 || now >= Deadline) return 0;
        var shop = current?.Shop;
        var cards = op switch
        {
            "buy" when shop?.Rewards == null => shop?.Offers,
            "reward" => shop?.Rewards,
            _ => null
        };
        if (current == null || !before.SameAdvice(current) ||
            cards?.Any(o => o.Slot == slot && o.Name == name) != true)
        {
            blocked = true;
            return 0;
        }
        return now < next ? 0 : retries + 1;
    }

    internal void Sent(long now)
    {
        if (++retries == 1) next = now + 250;
        else Deadline = now + 1500;
    }
}
