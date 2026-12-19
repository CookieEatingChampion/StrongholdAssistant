using System.Diagnostics;
using System.Net.Http.Headers;
using System.Security.Cryptography;
using System.Text;
using System.Text.Json;

namespace StrongholdAssistant.Desktop;

internal sealed record DiagnosticSource(string Device, string Requested, string Actual, int Width = 0, int Height = 0)
{
    internal DiagnosticSource WithFrame(CaptureSize size) =>
        this with { Actual = size.Actual, Width = size.Width, Height = size.Height };
}

internal sealed record DiagnosticSample(DiagnosticSource Source, string Issue, object? Result = null,
    byte[]? Image = null, ReviewedUnit[]? Edits = null, ReviewedUnit[]? Labels = null)
{
    public DateTimeOffset Created { get; init; } = DateTimeOffset.Now;
}

internal static class DiagnosticTransport
{
    internal const string Local = "http://127.0.0.1:17863";
    private static readonly HttpClient Client = new(new HttpClientHandler
    {
        AllowAutoRedirect = false, UseCookies = false
    }) { Timeout = TimeSpan.FromSeconds(25), MaxResponseContentBufferSize = 65536 };
    private static readonly SemaphoreSlim Sending = new(1);
    private static string Root => Path.Combine(GameBridge.ConfigDirectory, "feedback", "outbox");
    private static string Digest(byte[] bytes) => Convert.ToHexString(SHA256.HashData(bytes));
    private static string Folder(Uri endpoint) => Path.Combine(Root, Digest(Encoding.UTF8.GetBytes(endpoint.AbsoluteUri)));

    internal static Uri Endpoint(string address)
    {
        if (!Uri.TryCreate(address.Trim().TrimEnd('/'), UriKind.Absolute, out var uri)
            || !(uri.Scheme == "https" || uri.Scheme == "http" && uri.Host == "127.0.0.1")
            || uri.UserInfo != "" || uri.Query != "" || uri.Fragment != "")
            throw new ArgumentException("请填写 HTTPS 接收地址或本机 http://127.0.0.1:17863");
        return new Uri(uri.AbsoluteUri.TrimEnd('/') + "/submit");
    }

    internal static string[] Pending(Uri endpoint) =>
        Directory.Exists(Folder(endpoint)) ? Directory.GetFiles(Folder(endpoint), "*.json") : [];

    internal static async Task Discard(Uri endpoint)
    {
        await Sending.WaitAsync();
        try { foreach (var file in Pending(endpoint)) File.Delete(file); }
        finally { Sending.Release(); }
    }

    internal static async Task Enqueue(Uri endpoint, byte[] data)
    {
        if (data.Length > 16 * 1024 * 1024) throw new ArgumentException("超过 16 MiB，请取消截图或精简内容");
        var folder = Folder(endpoint);
        Directory.CreateDirectory(folder);
        var path = Path.Combine(folder, Digest(data) + ".json");
        var tmp = path + "." + Guid.NewGuid().ToString("N") + ".tmp";
        try
        {
            await File.WriteAllBytesAsync(tmp, data);
            File.Move(tmp, path, true);
        }
        finally { File.Delete(tmp); }
    }

    internal static async Task<string> Flush(Uri endpoint, string key, CancellationToken cancel)
    {
        await Sending.WaitAsync(cancel);
        try
        {
            var errors = new List<string>();
            foreach (var file in Pending(endpoint))
            {
                cancel.ThrowIfCancellationRequested();
                var bytes = await File.ReadAllBytesAsync(file, cancel);
                var hash = Digest(bytes);
                if (hash != Path.GetFileNameWithoutExtension(file)) { errors.Add("队列文件已变动"); continue; }
                using var request = new HttpRequestMessage(HttpMethod.Post, endpoint) { Content = new ByteArrayContent(bytes) };
                request.Content.Headers.ContentType = new MediaTypeHeaderValue("application/json");
                request.Headers.Authorization = new AuthenticationHeaderValue("Bearer", key);
                using var response = await Client.SendAsync(request, cancel);
                if (!response.IsSuccessStatusCode)
                {
                    if ((int)response.StatusCode is 408 or 429 or >= 500)
                        throw new HttpRequestException("接收端暂时不可用");
                    errors.Add($"HTTP {(int)response.StatusCode}");
                    if ((int)response.StatusCode is 400 or 413) continue;
                    break;
                }
                using var json = JsonDocument.Parse(await response.Content.ReadAsByteArrayAsync(cancel));
                if (!json.RootElement.TryGetProperty("id", out var id) ||
                    !string.Equals(id.GetString(), hash, StringComparison.OrdinalIgnoreCase))
                    throw new InvalidDataException("接收端未确认内容");
                File.Delete(file);
            }
            return errors.Count == 0 ? "上传完成" : "已保留未发送记录 · " + string.Join("、", errors.Distinct());
        }
        finally { Sending.Release(); }
    }
}

internal sealed class DiagnosticHost : IDisposable
{
    private Process? _process;
    private string? _admin;
    public string? UploadKey { get; private set; }
    public bool Running => _process is { HasExited: false };

    public async Task Open()
    {
        if (!Running)
        {
            Dispose();
            var process = Process.Start(GameBridge.Worker("--feedback-server")) ?? throw new IOException("启动失败");
            _process = process;
            process.BeginErrorReadLine();
            try
            {
                var line = await process.StandardOutput.ReadLineAsync().WaitAsync(TimeSpan.FromSeconds(30));
                using var json = JsonDocument.Parse(line ?? throw new IOException("后台未启动，请检查端口 17863 是否被占用"));
                _admin = json.RootElement.GetProperty("admin").GetString();
                UploadKey = json.RootElement.GetProperty("upload").GetString();
            }
            catch { Dispose(); throw; }
        }
        Process.Start(new ProcessStartInfo(DiagnosticTransport.Local + "/#" + _admin) { UseShellExecute = true });
    }

    public void Dispose()
    {
        if (_process == null) return;
        if (Running) _process.StandardInput.Close();
        _process.Dispose();
        _process = null;
        _admin = UploadKey = null;
    }
}
