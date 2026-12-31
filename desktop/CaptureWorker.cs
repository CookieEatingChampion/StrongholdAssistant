using System.Diagnostics;
using System.Text.Json;

namespace StrongholdAssistant.Desktop;

internal sealed class CaptureWorker : IDisposable
{
    private static readonly JsonSerializerOptions JsonOptions = new(JsonSerializerDefaults.Web);
    private readonly SemaphoreSlim _writes = new(1);
    private readonly Dictionary<int, TaskCompletionSource<JsonElement>> _pending = [];
    private Process? _process;
    internal int? WorkerId => _process is { HasExited: false } worker ? worker.Id : null;
    private int _nextId;
    private bool _disposed;

    public event Action<string>? StatusChanged;
    public event Action<string>? ShopRecognized;
    public event Action<int>? RoundChanged;
    public event Action<string>? Stopped;

    public string PcMethod { get; set; } = "FramePool";

    internal async Task ResetRoundAsync()
    {
        if (_process is { HasExited: false } worker)
            await SendAsync(worker, new { action = "resetRound" });
    }

    internal Task<ReverseGesture> LocateReverseAsync(long hwnd, string op, int slot, string method, CurrentRoster roster, uint? sale = null, uint? discard = null, uint? item = null, uint? target = null, bool reuse = false, int row = -1, int col = -1) =>
        RequestAsync<ReverseGesture>(id => new { action = "reverseLocate", id, hwnd, op, slot, method, discard, item, reuse, destination = new[] { row, col }, pcMethod = PcMethod,
            units = roster.Units.Select(u => new { u.Row, u.Col, u.Name, u.Equipment, eligible = target.HasValue ? u.Instance == target : sale.HasValue ? u.Instance == sale : ReverseSteps.Eligible(op, u) }),
            loose = roster.LoosePositions ?? [] }, 15);

    internal Task<bool> ExecuteReverseAsync(int ticket, double speed = 1, int[]? keys = null, bool singleClick = false) =>
        RequestAsync<bool>(id => new { action = "reverseExecute", id, ticket, speed, keys, singleClick }, 10);

    internal Task<bool> ExecuteDirectAsync(long hwnd, string op, string method, ReverseGesture gesture,
        double speed = 1, int[]? keys = null, bool singleClick = false) =>
        RequestAsync<bool>(id => new { action = "reverseDirect", id, hwnd, op, method, gesture, speed, keys, singleClick }, 10);

    internal Task<bool> ReleaseReverseAsync() =>
        RequestAsync<bool>(id => new { action = "reverseRelease", id }, 15);

    internal Task<string[]> CaptureBountiesAsync(string device,int turn) =>
        RequestAsync<string[]>(id => new { action = "bountyCapture", id, device, turn, pcMethod = PcMethod }, 25);

    public Task<CaptureSize> CaptureAsync(string device, string output) =>
        RequestAsync<CaptureSize>(id => new { action = "capture", id, device, pcMethod = PcMethod, output }, 45);

    internal Task<CaptureSize> CaptureOpeningAsync(string device, string output, bool panelOnly) =>
        RequestAsync<CaptureSize>(id => new { action = "openingCapture", id, device, panelOnly, pcMethod = PcMethod, output }, 45);

    internal async Task CancelOpeningAsync()
    {
        if (_process is { HasExited: false } worker)
            await SendAsync(worker, new { action = "cancelOpening" });
    }

    public Task<CaptureSize> CaptureSceneAsync(string device, string output, string shopOutput) =>
        RequestAsync<CaptureSize>(id => new { action = "sceneCapture", id, device, pcMethod = PcMethod,
            output, shopOutput }, 45);

    public Task<Recognition> RecognizeAsync(string file) =>
        RequestAsync<Recognition>(id => new { action = "recognize", id, file }, 75);

    public Task<StartupWarmup> WarmupAsync(string device, bool connect) =>
        RequestAsync<StartupWarmup>(id => new { action = "warmup", id, device, pcMethod = PcMethod, connect }, 75);

    private async Task<T> RequestAsync<T>(Func<int, object> makeRequest, int seconds)
    {
        var worker = GetOrStart();
        var id = ++_nextId;
        var reply = new TaskCompletionSource<JsonElement>(TaskCreationOptions.RunContinuationsAsynchronously);
        _pending.Add(id, reply);
        try
        {
            await SendAsync(worker, makeRequest(id));
            var result = await reply.Task.WaitAsync(TimeSpan.FromSeconds(seconds));
            return result.Deserialize<T>(JsonOptions) ??
                throw new InvalidOperationException("截图服务返回空结果");
        }
        catch (TimeoutException)
        {
            var reason = $"截图或识别服务 {seconds} 秒未返回，正在重置服务";
            _pending.Remove(id);
            Abort(worker, reason);
            throw new TimeoutException(reason);
        }
        finally
        {
            _pending.Remove(id);
        }
    }

    public async Task SetHighlightAsync(string device, string[] targets, bool enabled, bool fastHighlight,
        ShopOffer[]? offers, int shopScale, int shopOffsetX, int shopOffsetY, bool preview)
    {
        var worker = enabled ? GetOrStart() : _process;
        if (worker != null)
            await SendAsync(worker, new { action = "highlight", enabled, fastHighlight, offers,
                shopScale, shopOffsetX, shopOffsetY, preview, device, pcMethod = PcMethod, targets });
    }

    internal async Task NotifyShopAsync(ShopOffer[]? offers)
    {
        if (_process is { HasExited: false } worker)
            await SendAsync(worker, new { action = "shopChanged", offers });
    }

    private Process GetOrStart()
    {
        ObjectDisposedException.ThrowIf(_disposed, this);
        if (_process != null)
            return _process;
        var worker = Process.Start(GameBridge.Worker("--capture-service")) ??
            throw new InvalidOperationException("无法启动共享截图服务");
        _process = worker;
        _ = WatchAsync(worker);
        return worker;
    }

    private async Task SendAsync(Process worker, object request)
    {
        await _writes.WaitAsync();
        try
        {
            if (_process != worker || worker.HasExited)
                throw new InvalidOperationException("截图服务已退出");
            await worker.StandardInput.WriteLineAsync(JsonSerializer.Serialize(request, JsonOptions));
            await worker.StandardInput.FlushAsync();
        }
        catch (IOException error)
        {
            const string reason = "截图服务通信已断开，正在释放截图控制器";
            Abort(worker, reason);
            throw new InvalidOperationException(reason, error);
        }
        finally
        {
            _writes.Release();
        }
    }

    private async Task WatchAsync(Process worker)
    {
        var diagnostics = GameBridge.ReadDiagnosticsAsync(worker);
        var reason = "截图服务已退出";
        try
        {
            while (await worker.StandardOutput.ReadLineAsync() is { } line)
            {
                if (_process == worker && (line.StartsWith('"') || line.StartsWith('{')))
                    Receive(worker, line);
            }
            reason = await diagnostics ?? reason;
        }
        catch (Exception error) when (error is IOException or JsonException or InvalidOperationException)
        {
            reason = $"无法读取截图服务 · {error.Message}";
        }
        finally
        {
            if (_process == worker)
                Abort(worker, reason);
            worker.Dispose();
        }
    }

    private void Receive(Process worker, string line)
    {
        using var message = JsonDocument.Parse(line);
        var response = message.RootElement;
        if (response.ValueKind == JsonValueKind.String)
        {
            StatusChanged?.Invoke(response.GetString() ?? "");
            return;
        }

        if (response.TryGetProperty("round", out var round) && round.TryGetInt32(out var number))
        {
            RoundChanged?.Invoke(number);
            return;
        }
        if (response.TryGetProperty("fatal", out var fatal))
        {
            Abort(worker, $"{fatal.GetString()}，正在重置截图服务");
            return;
        }
        if (response.TryGetProperty("event", out var eventName) &&
            eventName.GetString() == "shop_recognized" &&
            response.TryGetProperty("text", out var shopText))
        {
            ShopRecognized?.Invoke(shopText.GetString() ?? "");
            return;
        }
        if (!response.TryGetProperty("id", out var id) || !_pending.TryGetValue(id.GetInt32(), out var reply))
            return;

        if (response.TryGetProperty("error", out var error))
            reply.TrySetException(new InvalidOperationException(error.GetString()));
        else if (response.TryGetProperty("result", out var result))
            reply.TrySetResult(result.Clone());
        else
            reply.TrySetException(new InvalidOperationException("截图服务返回空结果"));
    }

    private void Abort(Process worker, string reason)
    {
        if (_process != worker)
            return;
        _process = null;
        foreach (var reply in _pending.Values)
            reply.TrySetException(new InvalidOperationException(reason));
        _pending.Clear();
        TryKill(worker);
        Stopped?.Invoke(reason);
    }

    private static void TryKill(Process worker)
    {
        try
        {
            if (!worker.HasExited)
                worker.Kill(entireProcessTree: true);
        }
        catch (InvalidOperationException) { }
        catch (System.ComponentModel.Win32Exception) { }
    }

    private static async Task CloseAsync(Process worker)
    {
        try
        {
            worker.StandardInput.Close();
            await worker.WaitForExitAsync().WaitAsync(TimeSpan.FromSeconds(6));
        }
        catch (TimeoutException) { TryKill(worker); }
        catch (IOException) { TryKill(worker); }
        catch (InvalidOperationException) { }
    }

    public void Dispose()
    {
        _disposed = true;
        var worker = _process;
        _process = null;
        foreach (var reply in _pending.Values)
            reply.TrySetCanceled();
        _pending.Clear();
        if (worker != null)
            _ = CloseAsync(worker);
    }
}
