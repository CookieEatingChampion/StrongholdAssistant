using System.Buffers.Binary;
using System.Text;

namespace StrongholdAssistant.Desktop;

internal sealed record LiveBond(string Name, int Stacks, int People, bool Active);
internal sealed record LiveBans(string[] Names, Dictionary<string,string[]>? Exclusions);
internal sealed record MatchProgress(MatchPhase? Phase, int Round, string? MapId, string? Key,
    LiveBans? Bans, LiveBans[] Candidates, LiveBond[] Bonds, string[]? Draft=null);

internal sealed partial class RosterState
{
    // v3.1.1 wire identifiers, indexed from one.
    private static readonly (string Key, string Name)[] Definitions = [
        ("", ""),
        ("yanShip", "炎"),
        ("sargonShip", "萨尔贡"),
        ("victoriaShip", "维多利亚"),
        ("kjeragShip", "谢拉格"),
        ("egirShip", "阿戈尔"),
        ("siracusaShip", "叙拉古"),
        ("kazimierzShip", "卡西米尔"),
        ("ursusShip", "乌萨斯"),
        ("iberiaShip", "伊比利亚"),
        ("lethaniaShip", "莱塔尼亚"),
        ("preciShip", "精准"),
        ("swiftShip", "迅捷"),
        ("skillfulShip", "灵巧"),
        ("steadShip", "坚守"),
        ("deputShip", "助力"),
        ("visiShip", "远见"),
        ("miraShip", "奇迹"),
        ("investShip", "投资人"),
        ("raidShip", "突袭"),
        ("indomShip", "不屈"),
        ("maniShip", "调和"),
        ("emptyShip", "协防干员"),
        ("soloShip", "独行"),
        ("suntShip", "绝技"),
        ("docShip", "聚合"),
        ("arcaneShip", "奥术"),
    ];
    private string? matchKey;
    private LiveBans? bans;
    private LiveBond[] bonds = [];
    internal LiveBans[] Candidates { get; set; } = [];
    internal MatchProgress Progress => Connected
        ? new(Phase, round, MapId, matchKey, bans, Candidates, bonds, draft)
        : new(null, 0, null, null, null, Candidates, []);

    private static string? BondName(string key) => Definitions.Skip(1).FirstOrDefault(d => d.Key == key).Name;

    private static LiveBond[]? ReadTable(ref Reader r, bool delta = false)
    {
        if (r.Rest.Length < 2) return null;
        int n = r.Count();
        if (n >= Definitions.Length || !delta && n != Definitions.Length - 1 || r.Rest.Length < n * 7) return null;
        var rows = new Dictionary<int,LiveBond>();
        for (int i = 0; i < n; i++)
        {
            var row = r.Rest[..7];
            r.Rest = r.Rest[7..];
            int id = row[5];
            if (id < 1 || id >= Definitions.Length || row[0] > 1 || row[3] != 0 || row[4] != 0 ||
                !rows.TryAdd(id,new(Definitions[id].Name, BinaryPrimitives.ReadUInt16BigEndian(row[1..]), row[6], row[0] == 1)))
                return null;
        }
        return rows.OrderBy(x => x.Key).Select(x => x.Value).ToArray();
    }

    private void Receipt(ReadOnlySpan<byte> body)
    {
        if (outsidePrep || seat == 0 || viewing != 0 && viewing != seat || body.Length < 5 || body[0] != seat) return;
        int n = BinaryPrimitives.ReadUInt16BigEndian(body[1..]);
        if (n > 40 || body.Length < 5 + n * 10) return;
        var r = new Reader(body[(3 + n*10)..]);
        if (ReadTable(ref r, true) is not { } changes || !r.Rest.IsEmpty) return;
        if (changes.Length > 0)
            bonds = changes.Concat(bonds).DistinctBy(b => b.Name).OrderByDescending(b => b.Active).ThenBy(b => b.Name).ToArray();
        SetPositions(body.Slice(3,n*10),n);
    }

    private void BattleTable(ReadOnlySpan<byte> body)
    {
        var r = new Reader(body);
        if (body.Length < 2 || r.Count() != 4 || seat == 0) return;
        LiveBond[]? mine = null;
        var seen = new HashSet<int>();
        for (int i = 0; i < 4; i++)
        {
            if (r.Rest.IsEmpty) return;
            int player = r.Rest[0];
            r.Rest = r.Rest[1..];
            if (player is < 1 or > 4 || !seen.Add(player) || !ReadOwned(ref r,out _,out _) ||
                ReadTable(ref r) is not { } table) return;
            if (player == seat) mine = table;
        }
        if (mine != null && r.Rest.IsEmpty) bonds = mine;
    }

    private static Dictionary<string,string[]>? Exclusions(ref Reader r, out string? issue)
    {
        issue = "明细表结构不符合预期";
        if (r.Rest.Length < 2) return null;
        int count = r.Count();
        if (count is < 1 or > 24) return null;
        var groups = new Dictionary<string,string[]>();
        for (int i = 0; i < count; i++)
        {
            var name = BondName(Encoding.ASCII.GetString(Token(ref r.Rest,32)));
            if (name == null || r.Rest.Length < 2) return null;
            int n = r.Count();
            if (n > 40 || r.Rest.Length < 2*n) return null;
            var names = new HashSet<string>();
            for (int k = 0; k < n; k++)
            {
                int id = r.Count();
                if (id >= Cards.Length || Cards[id].Item)
                {
                    issue = $"盟约 {name} 的干员编号 {id} 无法映射到当前赛季干员";
                    return null;
                }
                names.Add(Cards[id].Name);
            }
            if (!groups.TryAdd(name,names.Order().ToArray())) return null;
        }
        issue = null;
        return groups;
    }

    internal void Room(ReadOnlySpan<byte> body)
    {
        if (body.Length < 18) return;
        var data = body[11..];
        if (!Token(ref data,64).StartsWith("mode_"u8)) return;
        bool hadCandidates = Candidates.Length > 0;
        Candidates = [];
        if (body[8] < 5) return;
        for (; data.Length >= 9; data = data[1..])
        {
            var r = new Reader(data);
            int n = r.Count();
            if (n is < 1 or > 4) continue;
            var sets = new List<LiveBans>();
            for (int i = 0; i < n; i++)
            {
                if (r.Rest.IsEmpty || r.Rest[0] != i) break;
                r.Rest = r.Rest[1..];
                if (Exclusions(ref r, out _) is not { } map) break;
                sets.Add(new(map.Keys.ToArray(), map));
            }
            if (sets.Count == n)
            {
                Candidates = sets.ToArray();
                if (!hadCandidates) ReportOpening($"收到候选禁用帧 802 · 已解析 {n} 组候选");
                return;
            }
        }
    }
}
