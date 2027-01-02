using System.Buffers.Binary;
using System.Text.Json;

namespace StrongholdAssistant.Desktop;

// Only the current round preview is read. Never decode the future spawn plan.
internal sealed partial class RosterState
{
    private sealed record Definition(string Name, bool Elite, bool Item);
    private sealed record Owned(Definition Card, uint[] Gear);
    private static readonly Definition[] Cards = Load();
    private static Definition[] Load()
    {
        using var stream = typeof(RosterState).Assembly.GetManifestResourceStream("roster-v311.json")!;
        return JsonSerializer.Deserialize<Definition[]>(stream)!;
    }

    private Dictionary<uint, Owned> pieces = [];
    private Dictionary<uint, Definition> equipment = [];
    private int seat, round, viewing;
    private EnemyBatch[] wave = [];

    // Read only the current preparation header, before the first player section.
    internal static EnemyBatch[] ReadPreview(ReadOnlySpan<byte> header, int turn)
    {
        var result = new List<EnemyBatch>();
        while (header.Length >= 13)
        {
            int at = header.IndexOf("enemy_"u8);
            if (at < 0) break;
            int n = at >= 2 ? BinaryPrimitives.ReadUInt16BigEndian(header[(at-2)..]) : 0;
            var rest = header[at..];
            header = rest[6..];
            if (at < 2 || header.IsEmpty || header[0] is < (byte)'0' or > (byte)'9') continue;
            if (n is < 7 or > 96 || rest.Length < n + 4 || rest[n+2] != turn ||
                rest[n+1] is 0 or > 60 || rest[n] >= 64) continue;
            if (rest[..n].IndexOfAnyExcept("abcdefghijklmnopqrstuvwxyz0123456789_"u8) >= 0) continue;
            int index = rest[n];
            if (result.Any(x => x.Index == index)) return [];
            result.Add(new(System.Text.Encoding.ASCII.GetString(rest[..n]), rest[n], rest[n+1]));
            header = rest[(n+4)..];
        }
        return result.ToArray();
    }

    private string[]? draft;

    // Only bounded, length-prefixed effect IDs in the current draft header.
    // Never infer ownership from ordering or from a future wave.
    internal static string[]? ReadDraft(ReadOnlySpan<byte> header)
    {
        var result=new List<string>();
        while(header.Length>2)
        {
            int at=header.IndexOf("enemyeffect_"u8);
            if(at<2) break;
            int size=BinaryPrimitives.ReadUInt16BigEndian(header[(at-2)..]);
            header=header[at..];
            if(size<15 || size>40 || header.Length<size ||
                header[12..size].IndexOfAnyExcept("0123456789_"u8)>=0) return null;
            result.Add(System.Text.Encoding.ASCII.GetString(header[..size]));
            if(result.Count>6) return null;
            header=header[size..];
        }
        return result.Count is 3 or 6 && result.Distinct().Count()==result.Count?result.ToArray():null;
    }

    private bool outsidePrep;
    internal MatchPhase? Phase { get; private set; }
    internal bool Terminal { get; private set; }
    internal string? MapId { get; private set; }
    internal int Round => round;
    internal const int QuietMs = 12000, ExpireMs = 180000;
    internal bool Connected => activity != 0 && Now - activity <= QuietMs;
    private string? syncIssue;
    private bool receivedOpening;
    private bool loggedFirstRound;
    internal event Action<string>? OpeningDiagnostic;

    internal void ReportOpening(string message) => OpeningDiagnostic?.Invoke(message);

    private void ReportFirstRound()
    {
        if (loggedFirstRound) return;
        loggedFirstRound = true;
        if (!receivedOpening)
            ReportOpening($"已收到第 {round} 回合，但当前连接尚未收到完整开局帧 300");
    }
    private long activity, session;
    private CurrentRoster? current;
    private LiveShop? shop;
    private string status = "等待本机对局，请在进入对局前开启";
    internal static long Now => DateTimeOffset.UtcNow.ToUnixTimeMilliseconds();
    internal string Status => activity != 0 && Now - activity > QuietMs ? "暂未收到对局数据，保留本局信息，等待同步" : status;

    internal CurrentRoster? Latest => Connected ? current : null;
    internal CurrentRoster Read() => Latest ?? throw new InvalidDataException(Status);

    internal void Reset(string message)
    {
        MapId = matchKey = null;
        bans = null;
        bonds = [];
        Phase = null;
        Terminal = false;
        session++;
        draft=null;
        seat = round = viewing = 0;
        wave = [];
        outsidePrep = receivedOpening = loggedFirstRound = false;
        activity = 0;
        syncIssue = null;
        Clear(message);
    }

    private void Clear(string message)
    {
        current = null;
        status = message;
        shop = null;
        pieces.Clear();
        equipment.Clear();
    }

    internal void Accept(bool server, int kind, ReadOnlySpan<byte> body)
    {
        if (Terminal && !(server && kind == 300)) return;
        // Silence alone is not a new match. A heartbeat must not reactivate stale actions.
        if (activity != 0 && !Connected)
        {
            if (Now - activity > ExpireMs) Reset("连接恢复，等待阵容同步");
            else
            {
                current = null;
                shop = null;
                status = "已恢复通信，等待本人棋盘同步";
                ReportOpening($"第 {round} 回合静默后恢复 · 保留本局信息，等待棋盘同步");
            }
        }
        activity = Now;
        if (kind is 1 or 2)
        {
            if (current == null && round == 0 && seat == 0 && viewing == 0)
                status = "只收到心跳，等待购买、换位或下一回合同步";
            return;
        }
        if (!server)
        {
            if (kind == 355 && body.Length == 1)
            {
                viewing = body[0];
                shop = null;
                current = null;
                status = "切换视角，等待本人棋盘同步";
            }
            else if (kind == 327 && body.Length >= 3 && !outsidePrep &&
                (viewing == 0 || viewing == seat))
            {
                SetPositions(body[3..], body[2]);
            }
            return;
        }
        if (kind == 328) { Receipt(body); return; }
        if (kind == 379) { BattleTable(body); return; }
        if (kind == 311)
        {
            outsidePrep = true;
            Phase = MatchPhase.Battle;
            Clear("回合结算，等待下一回合");
            return;
        }
        if (kind == 300)
        {
            Reset("已连接对局，等待本人阵容");
            activity = Now;
            Candidates = [];
            receivedOpening = true;
            ReportOpening($"收到开局帧 300 · {body.Length} 字节");
            var tail = SyncTail(body);
            if (tail.Length >= 11) Accept(true, 302, tail);
            return;
        }
        if (kind == 302 && body.Length >= 11 && body[0] == 0 && body[1] is 7 or 8 && body[2] <= 30)
        {
            Terminal = true;
            outsidePrep = true;
            Phase = MatchPhase.Result;
            Clear("已收到本局最终结算");
            return;
        }
        if (kind == 302 && body.Length >= 11 && body[0] <= 4 && body[2] is >= 1 and <= 30)
        {
            if (round > body[2] && body[2] == 1) { Reset("新局同步"); activity = Now; }
            syncIssue = "回合同步中未匹配本人阵容";
            Clear("等待本人阵容同步");
            outsidePrep = body[1] is not (2 or 3 or 101 or 102 or 103);
            round = body[2];
            wave = [];
            draft=null;
            if (!outsidePrep && round <= 13)
            {
                int end = body.Length;
                for (int i = 16; i + 8 <= body.Length; i++)
                {
                    var h = body[(i-16)..i];
                    if (h[0] == 0 && h[1] == 0 && h[2] == 0 && h[4] is >= 1 and <= 4 &&
                        h[5] == 0 && h[6] <= 50 && h[7] == round && h[8] is >= 1 and <= 6)
                    { end = i - 16; break; }
                }
                if(body[1]==3) wave = ReadPreview(body[..end], round);
                if(round is 3 or 9 or 11 && end<body.Length)
                    draft=ReadDraft(body[..end]);
            }
            ReportFirstRound();
            Phase = body[1] switch
            {
                7 or 8 => MatchPhase.Result,
                100 => null,
                _ => outsidePrep ? MatchPhase.Battle : MatchPhase.Prep
            };
            if (outsidePrep) status = Phase == MatchPhase.Result ? "回合结算，保留上一份棋盘" : "非休整期，等下一回合再读取";
            if (body[0] is >= 1 and <= 4) seat = body[0];
            if (seat == 0 || (viewing != 0 && viewing != seat)) return;
            // A team sync contains multiple player sections. Only match the receiver's header.
            for (int i = 16; i + 8 <= body.Length; i++)
            {
                var h = body[(i-16)..i];
                if (h[0] != 0 || h[1] != 0 || h[2] != 0 || h[4] != seat || h[5] != 0 ||
                    h[6] > 50 || h[7] != round || h[8] is < 1 or > 6) continue;
                if (ReadContents(body[(i-12)..], h[11] != 1 || BinaryPrimitives.ReadUInt32BigEndian(h[12..]) != 0)) return;
            }
            return;
        }
        if (kind is not (306 or 354)) return;
        int offset = kind == 354 ? 7 : 0;
        if (body.Length < offset + 13) return;
        var player = body[offset..];
        if (player[0] is < 1 or > 4 || player[1] != 0 || player[2] > 50 || player[3] is < 1 or > 30) return;
        // A view-only snapshot cannot establish identity after spectating.
        if (kind == 306 && (seat == 0 && viewing != 0 || seat != 0 && player[0] != seat)) return;
        if (kind == 354 && seat != 0 && player[0] != seat) return;
        if (viewing != 0 && viewing != player[0]) return;
        if (outsidePrep && player[3] == round) return;
        if (player[3] == 1 && round > 1) { Reset("新局同步"); activity = Now; }
        outsidePrep = false;
        seat = player[0];
        if (round != player[3]) { wave = []; draft=null; }
        round = player[3];
        ReportFirstRound();
        syncIssue = "阵容同步格式不匹配";
        Clear("收到阵容同步，数据格式不匹配，可使用快捷截图");
        ReadContents(player);
    }

    private static ReadOnlySpan<byte> Token(ref ReadOnlySpan<byte> src, int max)
    {
        if (src.Length < 2) { src = default; return default; }
        int n = BinaryPrimitives.ReadUInt16BigEndian(src);
        if (n > max || n + 2 > src.Length) { src = default; return default; }
        var result = src.Slice(2, n);
        src = src[(2+n)..];
        return result;
    }

    // Reconnect messages can carry the current phase directly after the last bond map.
    private ReadOnlySpan<byte> SyncTail(ReadOnlySpan<byte> data)
    {
        if (!Token(ref data, 64).StartsWith("mode_"u8))
        {
            ReportOpening("开局解析失败 · 无法识别模式字段");
            return default;
        }
        var map = Token(ref data, 64);
        if (map.Length != 17 || !map.StartsWith("act3autochess_m"u8))
        {
            ReportOpening("开局解析失败 · 地图字段不符合预期");
            return default;
        }
        MapId = System.Text.Encoding.ASCII.GetString(map);
        Token(ref data, 64);
        Token(ref data, 64);
        if (data.Length < 7)
        {
            ReportOpening("开局解析失败 · 地图之后缺少种子或禁用列表头");
            return default;
        }
        matchKey = $"{MapId}/{BinaryPrimitives.ReadUInt32BigEndian(data)}";
        int count = BinaryPrimitives.ReadUInt16BigEndian(data[5..]);
        if (count is < 1 or > 24)
        {
            ReportOpening($"开局解析失败 · 禁用盟约数量 {count} 超出支持范围");
            return default;
        }
        data = data[7..];
        var bonds = new HashSet<string>();
        for (int i = 0; i < count; i++)
        {
            var bond = Token(ref data, 32);
            if (!bond.EndsWith("Ship"u8) || !bonds.Add(System.Text.Encoding.ASCII.GetString(bond)))
            {
                ReportOpening($"开局解析失败 · 第 {i + 1}/{count} 个禁用盟约标识无效、重复或截断");
                return default;
            }
        }
        var names = bonds.Select(BondName).OfType<string>().ToArray();
        if (names.Length == count)
        {
            bans = new(names, null);
            ReportOpening($"已解析禁用盟约 · {count} 项 · {MapId}");
        }
        else
            ReportOpening($"开局解析失败 · {count - names.Length}/{count} 个禁用盟约标识不在当前版本字典");
        string? detailError = null;
        var original = data;
        int remaining = 0;
        while (data.Length >= 11)
        {
            var mapReader = new Reader(data);
            var candidate = data[2..];
            bool match = BinaryPrimitives.ReadUInt16BigEndian(data) == count;
            data = data[1..];
            if (!match) continue;
            var missing = new HashSet<string>(bonds);
            while (missing.Count != 0)
            {
                var bond = Token(ref candidate, 32);
                if (candidate.Length < 2 || !missing.Remove(System.Text.Encoding.ASCII.GetString(bond))) break;
                int n = BinaryPrimitives.ReadUInt16BigEndian(candidate);
                if (n > 40 || candidate.Length < 2 + n*2) { match = false; break; }
                candidate = candidate[(2 + n*2)..];
            }
            if (match && missing.Count == 0)
            {
                if (bans != null && bans.Exclusions == null)
                {
                    if (Exclusions(ref mapReader, out detailError) is { } groups)
                        bans = new(names, groups);
                }
                data = candidate;
                remaining = candidate.Length;
            }
        }
        if (bans?.Exclusions is { } exclusions)
            ReportOpening($"已解析禁用干员明细 · {exclusions.Count} 组 · {exclusions.Values.SelectMany(group => group).Distinct().Count()} 名干员");
        else if (bans != null)
            ReportOpening("禁用干员明细缺失 · " + (detailError ?? "未找到与禁用盟约对应的明细表"));
        return remaining >= 11 ? original[^remaining..] : default;
    }

    private ref struct Reader(ReadOnlySpan<byte> data)
    {
        internal ReadOnlySpan<byte> Rest = data;
        internal ushort Count()
        {
            var n = BinaryPrimitives.ReadUInt16BigEndian(Rest);
            Rest = Rest[2..];
            return n;
        }
        internal uint Id()
        {
            var n = BinaryPrimitives.ReadUInt32BigEndian(Rest);
            Rest = Rest[4..];
            return n;
        }
    }

    private static LiveShop? ReadShop(ReadOnlySpan<byte> player)
    {
        int level = player[4], count = player[12];
        if (level is < 1 or > 6) return null;
        var offers = new List<ShopOffer>();
        for (int i = 0; i < count; i++)
        {
            var entry = player.Slice(13 + i * 5, 5);
            int slot = entry[0] + 1, code = BinaryPrimitives.ReadUInt16BigEndian(entry[2..]);
            if (slot > 6 || offers.Any(o => o.Slot == slot)) return null;
            var card = code < Cards.Length ? Cards[code] : null;
            offers.Add(new(slot, card?.Name ?? "待确认", card?.Item ?? false, entry[1], entry[4] != 0));
        }
        // Three free choices are a selection prompt, not ordinary store offers.
        ShopOffer[]? rewards = null;
        if (count == 3 && offers.All(o => o.Price == 0))
        {
            rewards = offers.OrderBy(o => o.Slot).Select((o, i) => o with { Slot = i + 1 }).ToArray();
            offers.Clear();
        }
        return new(player[5], level, level < 6 ? player[6] : null, offers.OrderBy(o => o.Slot).ToArray(), Rewards: rewards);
    }

    private static bool ReadOwned(ref Reader r, out Dictionary<uint,Owned> owned, out Dictionary<uint,Definition> items)
    {
        owned = [];
        items = [];
        if (r.Rest.Length < 2) return false;
        int count = r.Count();
        if (count > 38) return false;
        for (var i = 0; i < count; i++)
        {
            if (r.Rest.Length < 11) return false;
            var id = r.Id();
            var n = r.Count();
            if (id == 0 || n > 4 || r.Rest.Length < 4*n + 5) return false;
            var gear = new uint[n];
            for (var j = 0; j < n; j++) gear[j] = r.Id();
            var c = r.Count();
            if (c >= Cards.Length || Cards[c].Item || !owned.TryAdd(id, new(Cards[c], gear))) return false;
            r.Rest = r.Rest[3..];
        }
        if (r.Rest.Length < 2) return false;
        int itemCount = r.Count();
        if (itemCount > 64 || r.Rest.Length < itemCount*6) return false;
        for (int i = 0; i < itemCount; i++)
        {
            var id = r.Id();
            var c = r.Count();
            if (id == 0 || c >= Cards.Length || !Cards[c].Item || owned.ContainsKey(id) ||
                !items.TryAdd(id, Cards[c])) return false;
        }
        return true;
    }

    private bool ReadContents(ReadOnlySpan<byte> player, bool requireTable = false)
    {
        var data = player[12..];
        if (data.IsEmpty || data[0] > 6 || data.Length < 4 + data[0] * 5) return false;
        var r = new Reader(data[(2 + data[0] * 5)..]);
        if (!ReadOwned(ref r, out var owned, out var items) || r.Rest.Length < 4) return false;
        if (r.Count() != 0) return false;
        var positions = r.Count();
        if (positions > 40 || r.Rest.Length < positions * 10) return false;
        var tail = new Reader(r.Rest[(positions * 10)..]);
        var table = ReadTable(ref tail);
        if ((outsidePrep || requireTable) && table == null) return false;
        if (table != null) bonds = table;
        if (outsidePrep) return true;
        syncIssue = null;
        shop = ReadShop(player);
        pieces = owned;
        equipment = items;
        SetPositions(r.Rest[..(positions * 10)], positions);
        return true;
    }

    private void SetPositions(ReadOnlySpan<byte> data, int count)
    {
        current = null;
        status = "布局不完整，等待重新同步";
        if (count > 40 || data.Length != count * 10) return;
        var occupied = new HashSet<(int, int)>();
        var seen = new HashSet<uint>();
        var units = new List<CurrentPiece>();
        var looseCells = new List<(uint Id, int Col)>();
        for (int i = 0; i < count; i++)
        {
            var cell = data.Slice(i*10, 10);
            var id = BinaryPrimitives.ReadUInt32BigEndian(cell);
            int x = BinaryPrimitives.ReadInt16BigEndian(cell[4..]);
            int y = BinaryPrimitives.ReadInt16BigEndian(cell[6..]);
            if (cell[9] != 0)
            {
                if (cell[9] == 1 && x <= 0 && -y is >= 0 and < 10 && equipment.ContainsKey(id))
                    looseCells.Add((id, -y));
                continue;
            }
            int row = x <= 0 ? -1 : 5 - x;
            int col = x <= 0 ? -y : y - 2;
            if (id == 0 || !seen.Add(id) || !occupied.Add((row, col)) ||
                (x <= 0 ? col is < 0 or > 9 : row is < 0 or > 3 || col is < 1 or > 7)) return;
            var direction = x <= 0 ? "" : cell[8] switch { 0 => "up", 1 => "right", 2 => "down", 3 => "left", _ => "" };
            var unit = pieces.GetValueOrDefault(id);
            var gear = unit?.Gear.Select(e => equipment.GetValueOrDefault(e)?.Name ?? "未识别装备").ToArray() ?? [];
            var mask = unit?.Gear.Select((e,i) => equipment.GetValueOrDefault(e)?.Elite == true ? 1 << i : 0).Sum() ?? 0;
            units.Add(new(row, col, unit?.Card.Name ?? "未识别干员", unit?.Card.Elite, direction, gear, id, mask) { GearIds=unit?.Gear??[] });
        }
        if (pieces.Keys.Any(id => !seen.Contains(id))) return;
        Phase = MatchPhase.Prep;
        var worn = pieces.Values.SelectMany(p => p.Gear).ToHashSet();
        var looseItems = equipment.Where(e => !worn.Contains(e.Key)).OrderBy(e => e.Key).Select(e => e.Value).ToArray();
        var loose = looseItems.Select(item => item.Name).ToArray();
        current = new(Now, round, units.OrderBy(u => u.Row).ThenBy(u => u.Col).ToArray(), session, shop, loose,
            looseCells.Where(p => !worn.Contains(p.Id)).OrderBy(p => p.Col)
                .Select(p => new LoosePosition(p.Col, equipment[p.Id].Name, p.Id, equipment[p.Id].Elite)).ToArray(), equipment.Keys.Order().ToArray(),
            looseItems.Count(item => item.Elite && item.Name == ReverseSteps.Coin), wave);
        status = units.Any(u => u.Elite == null) ? (syncIssue ?? (round == 0 ? "仅收到站位，未收到本人阵容同步" : "站位已更新，部分身份待同步")) :
            $"{current.Turn} · 场上 {units.Count(u => u.Row >= 0)} 人 · 备战 {units.Count(u => u.Row < 0)} 人";
    }
}
