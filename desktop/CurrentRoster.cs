namespace StrongholdAssistant.Desktop;

internal sealed record CurrentRoster(long Time, int Round, CurrentPiece[] Units, long Session = 0)
{
    internal string Turn => Round > 0 ? $"第 {Round} 回合" : "回合待同步";

    internal bool Matches(CurrentRoster next) =>
        Session == next.Session && Round == next.Round && Units.Length == next.Units.Length &&
        Units.Zip(next.Units).All(pair =>
            pair.First with { Equipment = pair.Second.Equipment } == pair.Second &&
            pair.First.Equipment.SequenceEqual(pair.Second.Equipment));

    internal SceneReview Review()
    {
        var board = Units.Count(u => u.Row >= 0);
        var time = DateTimeOffset.FromUnixTimeMilliseconds(Time).ToLocalTime();
        return new($"当前阵容 · {Turn} · 场上 {board} 人 · 备战 {Units.Length - board} 人",
            $"本机读取 · {time:HH:mm:ss} · 手动修改将暂停自动刷新",
            true, 0, 0, 1, false,
            Units.OrderBy(u => u.Row).ThenBy(u => u.Col).Select(u => new SceneSpot(
                u.Row, u.Col, 0, 0, 0, 0, 0, 0, u.Name, u.Elite, [], "live", u.Direction, u.Equipment)).ToArray(), []);
    }
}

internal sealed record CurrentPiece(int Row, int Col, string Name, bool? Elite, string Direction, string[] Equipment);
