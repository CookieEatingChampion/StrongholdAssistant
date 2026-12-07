using System.Diagnostics;
using System.Text.Json;

namespace StrongholdAssistant.Desktop;

internal sealed class CaptureWorker : IDisposable
{
    private static readonly JsonSerializerOptions JsonOptions = new(JsonSerializerDefaults.Web);
    private readonly SemaphoreSlim _writes = new(1);
    private readonly Dictionary<int, TaskCompletionSource<CaptureSize>> _pending = [];
    private Process? _process;
    private int _nextId;
    private bool _disposed;

    public event Action<string>? StatusChanged;
    public event Action<string>? Stopped;

    public async Task<CaptureSize> CaptureAsync(string device, string output)
    {
        var worker = GetOrStart();
        var id = ++_nextId;
        var reply = new TaskCompletionSource<CaptureSize>(TaskCreationOptions.RunContinuationsAsynchronously);
        _pending.Add(id, reply);
        try
        {
            await SendAsync(worker, new { action = "capture", id, device, output });
            return await reply.Task.WaitAsync(TimeSpan.FromSeconds(45));
        }
        catch (TimeoutException)
        {
            const string reason = "截图服务 45 秒未返回，正在重置截图服务";
            _pending.Remove(id);
            Abort(worker, reason);
            throw new TimeoutException(reason);
        }
        finally
        {
            _pending.Remove(id);
        }
    }

    public async Task SetHighlightAsync(string device, string[] targets, bool enabled)
    {
        var worker = enabled ? GetOrStart() : _process;
        if (worker != null)
            await SendAsync(worker, new { action = "highlight", enabled, device, targets });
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

        if (response.TryGetProperty("fatal", out var fatal))
        {
            Abort(worker, $"{fatal.GetString()}，正在重置截图服务");
            return;
        }
        if (!response.TryGetProperty("id", out var id) || !_pending.TryGetValue(id.GetInt32(), out var reply))
            return;

        if (response.TryGetProperty("error", out var error))
            reply.TrySetException(new InvalidOperationException(error.GetString()));
        else if (response.TryGetProperty("result", out var result) &&
                 result.Deserialize<CaptureSize>(JsonOptions) is { } size)
            reply.TrySetResult(size);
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
