using System.Net;
using System.Security.Cryptography;
using System.Text.Json;

namespace StrongholdAssistant.Desktop;

internal sealed record UpdateCache(string? Envelope = null, DateTimeOffset Checked = default,
    DateTimeOffset Retry = default, int Failures = 0, string? LastSource = null,
    DateTimeOffset ApiReset = default)
{
    internal static UpdateCache Load(string path)
    {
        try
        {
            if (File.Exists(path) && new FileInfo(path).Length < 512000)
                return JsonSerializer.Deserialize<UpdateCache>(File.ReadAllText(path)) ?? new();
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or JsonException) { }
        return new();
    }

    internal void Save(string path)
    {
        Directory.CreateDirectory(Path.GetDirectoryName(path)!);
        File.WriteAllText(path + ".tmp", JsonSerializer.Serialize(this));
        File.Move(path + ".tmp", path, true);
    }

    internal DateTimeOffset Next(int hours) => Failures > 0 ? Retry : Checked.AddHours(hours);
    internal UpdateCache Failed(DateTimeOffset now) => this with
    {
        Failures = Math.Min(6, Failures + 1),
        Retry = now.AddMinutes(Math.Min(360, 15 * Math.Pow(2, Math.Clamp(Failures, 0, 5))))
    };
}

internal sealed record UpdateCheck(DesktopRelease? Release, UpdateCache Cache, string Detail);

internal static partial class DesktopUpdate
{
    internal static Version CurrentVersion => typeof(App).Assembly.GetName().Version ?? new Version(0, 0);
    private const string Repo = "CookieEatingChampion/StrongholdAssistant";
    private const string Web = "https://github.com/" + Repo + "/releases/";
    private static readonly Dictionary<string, string> Sources = new()
    {
        ["Pages"] = "https://cookieeatingchampion.github.io/StrongholdAssistant/latest.json",
        ["Release"] = Web + "latest/download/latest.json",
        ["API"] = "https://api.github.com/repos/" + Repo + "/releases/latest"
    };

    internal static HttpClientHandler Handler(string proxy)
    {
        if (proxy == "system") return new();
        if (proxy == "direct") return new() { UseProxy = false };
        if (!Uri.TryCreate(proxy, UriKind.Absolute, out var uri) ||
            uri.Scheme is not ("http" or "socks5") || uri.Port is < 1 or > 65535 ||
            uri.UserInfo != "" || uri.PathAndQuery != "/" || uri.Fragment != "")
            throw new ArgumentException("请填写 HTTP 或 SOCKS5 代理地址和端口，不包含账号、密码和路径");
        return new() { Proxy = new WebProxy(uri) };
    }

    internal static DesktopRelease Verify(string json, string? publicKey = null)
    {
        using var outer = JsonDocument.Parse(json);
        var payload = outer.RootElement.GetProperty("payload").GetBytesFromBase64();
        var signature = outer.RootElement.GetProperty("signature").GetBytesFromBase64();
        using var key = ECDsa.Create();
        if (publicKey == null)
        {
            using var reader = new StreamReader(typeof(DesktopUpdate).Assembly.GetManifestResourceStream("update-public.pem")!);
            publicKey = reader.ReadToEnd();
        }
        key.ImportFromPem(publicKey);
        if (!key.VerifyData(payload, signature, HashAlgorithmName.SHA256, DSASignatureFormat.Rfc3279DerSequence))
            throw new InvalidDataException("版本清单签名无效");
        using var doc = JsonDocument.Parse(payload);
        var release = doc.RootElement;
        var tag = release.GetProperty("tag_name").GetString();
        if (release.GetProperty("schema").GetInt32() != 1 || tag is not { Length: > 1 } ||
            !Version.TryParse(tag[1..], out var version) || version.Build < 0 || version.Revision >= 0 ||
            tag != "v" + version || tag == "v2.0.1")
            throw new InvalidDataException("版本清单格式错误");
        return Select(release, version, tag, CurrentVersion);
    }

    internal static async Task<UpdateCheck> ProbeAsync(UpdateCache cache, string source, string proxy,
        bool diagnose, CancellationToken token, HttpMessageHandler? transport = null, string? publicKey = null)
    {
        using var client = new HttpClient(transport ?? Handler(proxy)) { MaxResponseContentBufferSize = 256000 };
        client.DefaultRequestHeaders.UserAgent.ParseAdd("StrongholdAssistant/" + CurrentVersion);
        var notes = new List<string>();
        var now = DateTimeOffset.UtcNow;
        DesktopRelease? previous = null;
        if (cache.Envelope != null)
        {
            try { previous = Verify(cache.Envelope, publicKey); }
            catch (Exception e) when (InvalidManifest(e)) { cache = cache with { Envelope = null, Checked = default }; }
        }
        DesktopRelease? best = null;
        var result = cache;
        foreach (var (name, url) in Sources.OrderBy(s => s.Key == "API" ? 2 : s.Key == cache.LastSource ? 0 : 1))
        {
            if (!diagnose && source != "auto" && source != name) continue;
            if (name == "API" && cache.ApiReset > now)
            {
                notes.Add($"API 限流至 {cache.ApiReset.LocalDateTime:HH:mm}");
                continue;
            }
            using var timeout = CancellationTokenSource.CreateLinkedTokenSource(token);
            timeout.CancelAfter(TimeSpan.FromSeconds(10));
            async Task<string> Get(string address)
            {
                using var response = await client.GetAsync(address, timeout.Token);
                if (address == Sources["API"] && response.StatusCode is HttpStatusCode.Forbidden or HttpStatusCode.TooManyRequests)
                {
                    if (response.Headers.RetryAfter != null || response.StatusCode == HttpStatusCode.TooManyRequests ||
                        response.Headers.TryGetValues("X-RateLimit-Remaining", out var remaining) && remaining.Contains("0"))
                    {
                        var until = response.Headers.RetryAfter?.Date ?? now.Add(response.Headers.RetryAfter?.Delta ?? TimeSpan.FromMinutes(15));
                        if (response.Headers.TryGetValues("X-RateLimit-Reset", out var values) &&
                            long.TryParse(values.FirstOrDefault(), out var seconds) && seconds is > 0 and < 253402300800)
                            until = DateTimeOffset.FromUnixTimeSeconds(seconds);
                        result = result with { ApiReset = until };
                        throw new HttpRequestException($"限流至 {until.LocalDateTime:HH:mm}");
                    }
                }
                if (!response.IsSuccessStatusCode) throw new HttpRequestException($"HTTP {(int)response.StatusCode}");
                return await response.Content.ReadAsStringAsync(timeout.Token);
            }
            try
            {
                var json = await Get(url);
                string? expected = null;
                if (name == "API")
                {
                    using var api = JsonDocument.Parse(json);
                    expected = api.RootElement.GetProperty("tag_name").GetString();
                    if (expected == null || !System.Text.RegularExpressions.Regex.IsMatch(expected, @"\Av[0-9]+\.[0-9]+\.[0-9]+\z"))
                        throw new InvalidDataException("版本标签异常");
                    // 只取固定仓库下的签名附件，绝不直接信任 API 中的安装包。
                    json = await Get(Web + "download/" + expected + "/latest.json");
                }
                var release = Verify(json, publicKey);
                if (expected != null && release.Tag != expected || previous != null && release.Version < previous.Version ||
                    release.Version < new Version(CurrentVersion.ToString(3)))
                    throw new InvalidDataException("清单版本过旧或与发布标签不符");
                notes.Add($"{name} {release.Tag} 签名有效");
                if (best == null || best.Version < release.Version)
                {
                    best = release;
                    result = result with { Envelope = json, Checked = now, Retry = default, Failures = 0, LastSource = name };
                }
                if (!diagnose) break;
            }
            catch (OperationCanceledException) when (!token.IsCancellationRequested) { notes.Add(name + " 超时"); }
            catch (HttpRequestException e) { notes.Add(name + " " + (e.Message.StartsWith("HTTP ") || e.Message.StartsWith("限流") ? e.Message : "连接失败")); }
            catch (Exception e) when (InvalidManifest(e)) { notes.Add(name + " " + (e is InvalidDataException ? e.Message : "清单无效")); }
        }
        token.ThrowIfCancellationRequested();
        return new(best, best == null ? result.Failed(now) : result, string.Join(" · ", notes));
    }

    private static bool InvalidManifest(Exception e) => e is InvalidDataException or CryptographicException or
        FormatException or ArgumentException or InvalidOperationException or JsonException or KeyNotFoundException;

    internal static async Task<DesktopRelease?> CheckAsync(CancellationToken token = default)
    {
        var check = await ProbeAsync(new(), "auto", "system", false, token);
        return check.Release ?? throw new HttpRequestException(check.Detail);
    }
}
