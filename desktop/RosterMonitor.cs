using System.Buffers.Binary;
using System.Net.NetworkInformation;
using System.Net.Sockets;
using System.Runtime.InteropServices;

namespace StrongholdAssistant.Desktop;

// One match connection only. Never persist traffic or hand unrelated payloads to the roster decoder.
internal sealed class RosterMonitor : IDisposable
{
    private readonly object gate = new();
    private readonly RosterState state = new();
    private readonly Direction upstream = new(), downstream = new();
    private (uint Host, ushort Remote, ushort Local)? connection;
    private long lastSeen, roomSeen, finishedAt;
    private bool endPending;
    private readonly Direction room = new();
    private (uint Host, ushort Remote, ushort Local)? roomConnection;
    private CancellationTokenSource? lifetime;
    private string? error;
    internal event Action? ShopChanged;
    internal event Action<string> OpeningDiagnostic
    {
        add => state.OpeningDiagnostic += value;
        remove => state.OpeningDiagnostic -= value;
    }

    // null: use visual fallback, empty: synchronized without a visible shelf.
    internal ShopOffer[]? HighlightOffers
    {
        get
        {
            lock (gate)
            {
                if (error != null || !state.Connected) return null;
                if (state.Phase is MatchPhase.Battle or MatchPhase.Result) return [];
                return state.Latest?.Shop?.Offers;
            }
        }
    }

    internal string? Failure { get { lock (gate) return error; } }
    internal bool Connected { get { lock (gate) return state.Connected; } }
    internal string Status { get { lock (gate) return error ?? state.Status; } }
    internal (CurrentRoster? Roster, string Status) Snapshot()
    {
        lock (gate) return (error == null ? state.Latest : null, error ?? state.Status);
    }

    // Keep the shelf, bench and bonds from the same observation, even across round changes.
    internal (CurrentRoster Roster, LiveShop Shop, MatchProgress Progress)? PreparationSnapshot()
    {
        lock (gate)
        {
            if (error != null || !state.Connected || state.Phase != MatchPhase.Prep ||
                state.Latest is not { Shop: { } shop } roster) return null;
            var progress = state.Progress;
            return roster.Round == progress.Round ? (roster, shop, progress) : null;
        }
    }

    internal MatchProgress Progress
    {
        get { lock (gate) return state.Progress; }
    }
    internal bool TryTakeMatchEnd()
    {
        lock (gate)
        {
            bool ended = endPending || finishedAt != 0 && CurrentTime - finishedAt >= 3000;
            if (ended) { endPending = false; finishedAt = 0; }
            return ended;
        }
    }

    internal CurrentRoster Read()
    {
        lock (gate)
        {
            if (error != null) throw new InvalidDataException(error);
            return state.Read();
        }
    }

    internal void Start()
    {
        if (lifetime != null) return;
        var source = lifetime = new CancellationTokenSource();
        var token = source.Token;
        lock (gate) { error = null; Reset("准备连接 Npcap…", clearRoom: true); }
        _ = Task.Run(async () =>
        {
            try
            {
                while (!token.IsCancellationRequested)
                {
                    Listen(token);
                    await Task.Delay(3000, token);
                }
            }
            catch (OperationCanceledException) when (token.IsCancellationRequested) { }
            finally { lock (gate) source.Dispose(); }
        });
    }

    internal void Stop()
    {
        lock (gate)
        {
            lifetime?.Cancel();
            lifetime = null;
            error = null;
            Reset("监听已关闭", clearRoom: true);
        }
    }
    public void Dispose() => Stop();

    private void Reset(string message, bool clearRoom = false)
    {
        connection = null;
        if (clearRoom)
        {
            finishedAt = 0;
            endPending = false;
            roomConnection = null;
            room.Clear();
            state.Candidates = [];
        }
        upstream.Clear();
        downstream.Clear();
        state.Reset(message);
        ShopChanged?.Invoke();
    }

    private void Listen(CancellationToken token)
    {
        var handles = new List<IntPtr>();
        try
        {
            if (!OperatingSystem.IsWindows()) throw new IOException("本机阵容监听需要 Windows 和 Npcap");
            foreach (var adapter in NetworkInterface.GetAllNetworkInterfaces())
            {
                if (adapter.OperationalStatus != OperationalStatus.Up ||
                    adapter.NetworkInterfaceType == NetworkInterfaceType.Loopback) continue;
                var ip = adapter.GetIPProperties();
                var hosts = ip.UnicastAddresses.Where(a => a.Address.AddressFamily == AddressFamily.InterNetwork)
                    .Select(a => "host " + a.Address).ToArray();
                if (hosts.Length == 0) continue;
                var handle = Npcap.Open(adapter.Id, string.Join(" or ", hosts));
                if (handle != IntPtr.Zero) handles.Add(handle);
            }
            if (handles.Count == 0) throw new IOException("无法打开本机网络接口，请检查 Npcap、网卡和权限");
            lock (gate)
            {
                if (token.IsCancellationRequested) return;
                error = null;
                Reset("已开启，等待对局连接 · 请在进入对局前开启");
                state.ReportOpening($"监听已启动 · {handles.Count} 个 IPv4 接口 · 等待开局数据");
            }
            var bytes = new byte[65536];
            while (!token.IsCancellationRequested)
            {
                foreach (var handle in handles)
                {
                    for (int i = 0; i < 128; i++)
                    {
                        int size = Npcap.Next(handle, bytes);
                        if (size == 0) break;
                        lock (gate)
                        {
                            if (token.IsCancellationRequested) return;
                            Feed(bytes.AsSpan(0, size));
                        }
                    }
                }
                lock (gate)
                {
                    if (token.IsCancellationRequested) return;
                    if (roomConnection != null && CurrentTime - roomSeen > 12000)
                    {
                        roomConnection = null;
                        state.Candidates = [];
                    }
                    if (connection != null && CurrentTime - lastSeen > RosterState.ExpireMs)
                    {
                        state.ReportOpening("对局连续 3 分钟无数据，释放旧连接，继续监听");
                        Reset("等待当前对局");
                    }
                    bool wasTerminal = state.Terminal;
                    bool resumed = downstream.RecoverExpired(true, state);
                    if (state.Terminal && !wasTerminal) endPending = true;
                    resumed |= upstream.RecoverExpired(false, state);
                    room.RecoverExpired(true, state, isRoom: true);
                    if (resumed) ShopChanged?.Invoke();
                }
                if (token.WaitHandle.WaitOne(12)) break;
            }
        }
        catch (Exception ex)
        {
            lock (gate)
            {
                if (!token.IsCancellationRequested)
                {
                    Reset("监听已中断", clearRoom: true);
                    error = ex is IOException ? ex.Message : "无法使用 Npcap，请检查驱动或改用快捷截图";
                    error += " · 3 秒后自动重连";
                    state.ReportOpening(error);
                }
            }
        }
        finally { foreach (var handle in handles) Npcap.Close(handle); }
    }

    // Ethernet + IPv4 from interfaces with a local IPv4 address, no promiscuous mode.
    internal void Feed(ReadOnlySpan<byte> frame)
    {
        if (frame.Length < 54 || U16(frame[12..]) != 0x0800) return;
        var ip = frame[14..];
        int header = (ip[0] & 15) * 4, length = U16(ip[2..]);
        if (ip[9] != 6 || (ip[0] >> 4) != 4 || (U16(ip[6..]) & 0x3fff) != 0 ||
            header < 20 || length > ip.Length || length < header + 20) return;
        var tcp = ip[header..length];
        int start = (tcp[12] >> 4) * 4;
        if (start < 20 || start > tcp.Length) return;
        ushort src = U16(tcp), dst = U16(tcp[2..]);
        if (src is >= 6000 and <= 6009)
        {
            var roomKey = (U32(ip[12..]),src,dst);
            if ((tcp[13] & 5) != 0)
            {
                if (roomConnection == roomKey) { roomConnection = null; state.Candidates = []; }
                return;
            }
            if (start == tcp.Length) return;
            if (roomConnection != roomKey || CurrentTime - roomSeen > 12000)
            {
                room.Clear();
                roomConnection = roomKey;
                state.Candidates = [];
            }
            roomSeen = CurrentTime;
            room.Append(tcp[start..], U32(tcp[4..]), true, state, true);
            return;
        }
        bool server = src is >= 6100 and <= 6109;
        if (server == (dst is >= 6100 and <= 6109)) return;
        var key = (U32(ip[(server ? 12 : 16)..]), server ? src : dst, server ? dst : src);
        if (connection != null && (CurrentTime - lastSeen > RosterState.ExpireMs ||
            connection != key && CurrentTime - lastSeen > RosterState.QuietMs &&
            (server && (tcp[13] & 0x12) == 0x12 || tcp.Length - start >= 8 &&
                U32(tcp[(start+4)..]) is 300 or 302 or 306 or 354)))
            Reset("等待当前对局");
        if (connection != null && connection != key)
        {
            if (!server || tcp.Length - start < 16 || U32(tcp[(start+4)..]) != 300 ||
                !tcp[(start+10)..].StartsWith("mode_"u8)) return;
            Reset("收到新对局同步");
        }
        bool closing = (tcp[13] & 5) != 0;
        if (start == tcp.Length && closing)
        {
            CloseMatchConnection(tcp[13]);
            return;
        }
        if (start == tcp.Length)
        {
            // SYN-ACK identifies the server stream before any split frame header arrives.
            if (server && connection == null && (tcp[13] & 0x12) == 0x12)
            {
                connection = key;
                downstream.Begin(unchecked(U32(tcp[4..]) + 1));
                finishedAt = 0;
                lastSeen = CurrentTime;
            }
            return;
        }
        var data = tcp[start..];
        if (connection == null)
        {
            if (data.Length < 8 || U32(data) > 65536 || U32(data[4..]) is not (1 or 2 or 300 or 302 or 306 or 327 or 354))
                return;
            connection = key;
        }
        lastSeen = CurrentTime;
        var phase = state.Phase;
        bool wasTerminal = state.Terminal;
        var before = state.Latest;
        (server ? downstream : upstream).Append(data, U32(tcp[4..]), server, state);
        var after = state.Latest;
        if (state.Terminal && !wasTerminal)
            endPending = true;
        if (state.Connected && !state.Terminal)
            finishedAt = 0;
        if (closing)
        {
            CloseMatchConnection(tcp[13]);
            return;
        }
        if (phase != state.Phase || (before?.Shop == null) != (after?.Shop == null) ||
            (after?.Shop is { } shop && before?.Shop != null &&
             (before.Round != after.Round || !before.Shop.Offers.SequenceEqual(shop.Offers))))
            ShopChanged?.Invoke();
    }
    private void CloseMatchConnection(byte flags)
    {
        if (connection == null) return;
        if (state.Terminal || state.Phase == MatchPhase.Result)
            endPending = true;
        else if ((flags & 1) != 0 && state.Round > 0)
            finishedAt = CurrentTime;
        state.ReportOpening($"对局连接关闭 · 第 {state.Round} 回合 · {((flags & 4) != 0 ? "RST" : "FIN")} · 继续监听");
        Reset("对局连接已关闭");
    }

    private static long CurrentTime => Environment.TickCount64;
    private static ushort U16(ReadOnlySpan<byte> bytes) => BinaryPrimitives.ReadUInt16BigEndian(bytes);
    private static uint U32(ReadOnlySpan<byte> bytes) => BinaryPrimitives.ReadUInt32BigEndian(bytes);

    private sealed class Direction
    {
        private readonly byte[] buffer = new byte[65544];
        private int used;
        private uint? next;
        private readonly Dictionary<uint, byte[]> pending = [];
        private int pendingBytes;
        private long gapSince;
        private const int ReorderTimeoutMs = 1500;
        private const int MaxPendingBytes = 512 * 1024;
        private const int MaxPendingSegments = 96;

        internal void Clear()
        {
            next = null;
            used = 0;
            pending.Clear();
            pendingBytes = 0;
            gapSince = 0;
            Array.Clear(buffer);
        }

        internal void Begin(uint sequence) => next = sequence;

        internal void Append(ReadOnlySpan<byte> data, uint sequence, bool server, RosterState state, bool isRoom = false)
        {
            if (unchecked((int)(sequence - (next ?? sequence))) > 0)
            {
                if (pending.TryGetValue(sequence, out var existing) && existing.Length >= data.Length) return;
                pending[sequence] = data.ToArray();
                pendingBytes += data.Length - (existing?.Length ?? 0);
                if (gapSince == 0) gapSince = CurrentTime;
                if (pending.Count > MaxPendingSegments || pendingBytes > MaxPendingBytes)
                    RecoverGap(server, state, isRoom);
                return;
            }

            bool waiting = pending.Count > 0;
            Parse(data, sequence, server, state, isRoom);
            Drain(server, state, isRoom);
            if (waiting && pending.Count == 0 && next.HasValue && server && !isRoom)
                state.ReportOpening("对局下行分段已补齐 · 已继续解析");
        }

        internal bool RecoverExpired(bool server, RosterState state, bool isRoom = false)
        {
            if (gapSince == 0 || CurrentTime - gapSince < ReorderTimeoutMs) return false;
            RecoverGap(server, state, isRoom);
            return true;
        }

        private void RecoverGap(bool server, RosterState state, bool isRoom)
        {
            if (next is not uint expected || pending.Count == 0) return;
            uint first = pending.Keys.MinBy(sequence => unchecked((int)(sequence - expected)));
            if (server && !isRoom)
            {
                state.ReportOpening($"对局下行分段未补齐 · 缺 {unchecked(first - expected)} 字节 · 重新同步");
                state.Reset("对局数据不连续，等待重新同步");
            }
            if (isRoom) state.Candidates = [];
            used = 0;
            next = first;
            gapSince = CurrentTime;
            Drain(server, state, isRoom);
            // Bound memory even when queued segments contain several distinct gaps.
            if (pending.Count > MaxPendingSegments || pendingBytes > MaxPendingBytes) Clear();
        }

        private void Drain(bool server, RosterState state, bool isRoom)
        {
            while (next is uint expected)
            {
                uint? ready = null;
                foreach (uint sequence in pending.Keys)
                {
                    if (unchecked((int)(sequence - expected)) <= 0)
                    {
                        ready = sequence;
                        break;
                    }
                }
                if (ready is not uint start) break;
                byte[] segment = pending[start];
                pending.Remove(start);
                pendingBytes -= segment.Length;
                Parse(segment, start, server, state, isRoom);
            }
            if (pending.Count == 0) gapSince = 0;
        }

        private void Parse(ReadOnlySpan<byte> data, uint sequence, bool server, RosterState state, bool isRoom)
        {
            int delta = unchecked((int)(sequence - (next ?? sequence)));
            if (delta <= -data.Length) return;
            next = unchecked(sequence + (uint)data.Length);
            if (delta < 0) data = data[-delta..];
            while (!data.IsEmpty)
            {
                int size = Math.Min(buffer.Length - used, data.Length);
                data[..size].CopyTo(buffer.AsSpan(used));
                data = data[size..];
                used += size;
                int offset = 0;
                while (used - offset >= 8)
                {
                    var header = buffer.AsSpan(offset);
                    uint len = U32(header), kind = U32(header[4..]);
                    if (len > 65536 || kind > 65535) { Clear(); if (!isRoom) state.Reset("等待下一次有效同步"); return; }
                    if (used - offset < 8 + len) break;
                    if (isRoom)
                    {
                        if (kind == 802) state.Room(header.Slice(8, (int)len));
                    }
                    else if (server ? kind is 1 or 2 or 300 or 302 or 306 or 311 or 328 or 354 or 379 : kind is 1 or 2 or 327 or 355)
                        state.Accept(server, (int)kind, header.Slice(8, (int)len));
                    offset += 8 + (int)len;
                }
                if (offset > 0)
                {
                    used -= offset;
                    buffer.AsSpan(offset, used).CopyTo(buffer);
                    buffer.AsSpan(used, offset).Clear();
                }
            }
        }
    }
}

internal static class Npcap
{
    private const string Lib = "StrongholdRosterNpcap";
    private static string LibraryPath => Path.Combine(Environment.SystemDirectory, "Npcap", "wpcap.dll");
    internal static bool Installed => File.Exists(LibraryPath);
    static Npcap()
    {
        NativeLibrary.SetDllImportResolver(typeof(Npcap).Assembly, (name, _, _) =>
        {
            if (name != Lib) return IntPtr.Zero;
            var module = LoadLibraryExW(LibraryPath,
                IntPtr.Zero, 0x100 | 0x800);
            return module != IntPtr.Zero ? module : throw new DllNotFoundException();
        });
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct Filter { internal uint Length; internal IntPtr Code; }

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, ExactSpelling = true)]
    private static extern IntPtr LoadLibraryExW(string path, IntPtr reserved, int flags);
    [DllImport(Lib)] private static extern IntPtr pcap_open_live(string name, int size, int promiscuous, int timeout, byte[] error);
    [DllImport(Lib)] private static extern int pcap_datalink(IntPtr p);
    [DllImport(Lib)] private static extern int pcap_compile(IntPtr p, out Filter filter, string expr, int optimize, uint mask);
    [DllImport(Lib)] private static extern int pcap_setfilter(IntPtr p, ref Filter filter);
    [DllImport(Lib)] private static extern void pcap_freecode(ref Filter filter);
    [DllImport(Lib)] private static extern int pcap_setnonblock(IntPtr p, int enabled, byte[] error);
    [DllImport(Lib)] private static extern int pcap_next_ex(IntPtr p, out IntPtr header, out IntPtr bytes);
    [DllImport(Lib, EntryPoint = "pcap_close")] internal static extern void Close(IntPtr p);

    internal static IntPtr Open(string id, string local)
    {
        var err = new byte[256];
        var p = pcap_open_live(@"\Device\NPF_" + id, 65536, 0, 10, err);
        if (p == IntPtr.Zero) return p;
        bool ok = false;
        try
        {
            if (pcap_datalink(p) != 1 || pcap_setnonblock(p, 1, err) != 0 ||
                pcap_compile(p, out var filter, "ip and (tcp portrange 6100-6109 or tcp src portrange 6000-6009) and (" + local + ")", 1, uint.MaxValue) != 0)
                return IntPtr.Zero;
            try { ok = pcap_setfilter(p, ref filter) == 0; }
            finally { pcap_freecode(ref filter); }
            return ok ? p : IntPtr.Zero;
        }
        finally { if (!ok) Close(p); }
    }

    internal static int Next(IntPtr p, byte[] buffer)
    {
        int code = pcap_next_ex(p, out var header, out var ptr);
        if (code < 0) throw new IOException("网卡已断开，请重新开启阵容监听");
        if (code == 0) return 0;
        int count = Marshal.ReadInt32(header, 8);
        if ((uint)count > buffer.Length) return 0;
        Marshal.Copy(ptr, buffer, 0, count);
        return count;
    }
}
