using System.Net;
using System.Net.Http.Headers;
using System.Text.Json;

namespace StrongholdAssistant.Desktop;

internal sealed record DesktopRelease(Version Version, string Tag, Uri DownloadUrl, string Hash, long Size,
    DesktopRelease? Patch = null)
{
    internal string Description => Patch is null ? $"完整包 {Size / 1048576.0:F1} MB"
        : $"增量包 {Patch.Size / 1048576.0:F1} MB · 完整包 {Size / 1048576.0:F1} MB";
}

internal static class DesktopUpdate
{
    private const string LatestRelease =
        "https://api.github.com/repos/CookieEatingChampion/StrongholdAssistant/releases/latest";

    internal static Version CurrentVersion => typeof(App).Assembly.GetName().Version ?? new Version(0, 0);

    internal static async Task<DesktopRelease?> CheckAsync(CancellationToken token = default)
    {
        using var client = new HttpClient { Timeout = TimeSpan.FromSeconds(15) };
        using var request = new HttpRequestMessage(HttpMethod.Get, LatestRelease);
        request.Headers.UserAgent.Add(new ProductInfoHeaderValue("StrongholdAssistant", CurrentVersion.ToString()));
        request.Headers.Accept.Add(new MediaTypeWithQualityHeaderValue("application/vnd.github+json"));
        using var response = await client.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, token);
        if (response.StatusCode is HttpStatusCode.Forbidden or HttpStatusCode.TooManyRequests)
        {
            if (response.Headers.TryGetValues("X-RateLimit-Reset", out var values) &&
                long.TryParse(values.FirstOrDefault(), out var seconds))
            {
                var reset = DateTimeOffset.FromUnixTimeSeconds(seconds).ToLocalTime();
                throw new HttpRequestException($"GitHub 限制了请求，请在 {reset:HH:mm} 后重试");
            }
            throw new HttpRequestException("GitHub 暂时拒绝请求，请稍后重试");
        }
        if (response.StatusCode == HttpStatusCode.NotFound)
            return null;
        response.EnsureSuccessStatusCode();
        using var document = JsonDocument.Parse(await response.Content.ReadAsStreamAsync());
        var release = document.RootElement;
        var tag = release.GetProperty("tag_name").GetString() ?? "";
        if (!tag.StartsWith('v') || !Version.TryParse(tag[1..], out var version))
            throw new InvalidOperationException("发布版本号格式不正确");
        return Select(release, version, tag, CurrentVersion);
    }

    internal static DesktopRelease Select(JsonElement release, Version version, string tag, Version installed)
    {
        const string prefix = "StrongholdAssistant-Desktop-win-x86_64-";
        var archive = $"{prefix}{tag}.zip";
        var delta = $"{prefix}v{installed.ToString(3)}-to-{tag}.zip";
        DesktopRelease? full = null, patch = null;
        foreach (var asset in release.GetProperty("assets").EnumerateArray())
        {
            var name = asset.GetProperty("name").GetString();
            if (name != archive && name != delta) continue;
            var expected = $"https://github.com/CookieEatingChampion/StrongholdAssistant/releases/download/{tag}/{name}";
            if (!asset.TryGetProperty("browser_download_url", out var address) || address.GetString() != expected ||
                !asset.TryGetProperty("size", out var length) || !length.TryGetInt64(out long size) ||
                size <= 0 || size > 1024L * 1024 * 1024 ||
                !asset.TryGetProperty("digest", out var field) || field.GetString() is not { Length: 71 } digest ||
                !digest.StartsWith("sha256:", StringComparison.Ordinal) || !digest[7..].All(Uri.IsHexDigit))
            {
                if (name == delta) continue;
                throw new InvalidDataException("完整包地址、大小或 SHA-256 无效");
            }
            var package = new DesktopRelease(version, tag, new Uri(expected), digest[7..].ToUpperInvariant(), size);
            if (name == archive) full = package;
            else patch = package;
        }
        if (full == null) throw new InvalidOperationException($"{tag} 尚无 Windows 桌面版下载包，请稍后重试");
        return patch != null && patch.Size < full.Size ? full with { Patch = patch } : full;
    }

    internal static async Task<DesktopRelease> PrepareAsync(DesktopRelease release, IProgress<int> progress,
        CancellationToken token, Action fallback)
    {
        if (release.Patch is { } patch)
        {
            try
            {
                await DownloadAsync(patch, progress, token);
                using var file = DesktopInstaller.Verified(Path.Combine(DesktopInstaller.Folder, patch.Hash + ".zip"), patch.Hash);
                using var zip = new System.IO.Compression.ZipArchive(file);
                DesktopInstaller.CheckDelta(zip, DesktopInstaller.Root, patch.Version, token);
                return patch;
            }
            catch (Exception error) when (!token.IsCancellationRequested && error is
                IOException or InvalidDataException or UnauthorizedAccessException or HttpRequestException or
                JsonException or OperationCanceledException)
            {
                fallback();
                progress.Report(0);
            }
        }
        await DownloadAsync(release, progress, token);
        return release;
    }

    internal static async Task DownloadAsync(DesktopRelease release, IProgress<int> progress, CancellationToken token,
        HttpMessageHandler? transport = null)
    {
        var folder = DesktopInstaller.Folder;
        Directory.CreateDirectory(folder);
        var path = Path.Combine(folder, release.Hash + ".zip");
        if (File.Exists(path))
        {
            try { using var cached = DesktopInstaller.Verified(path, release.Hash); return; }
            catch (InvalidDataException) { File.Delete(path); }
        }
        var temp = path + ".part";
        using var client = new HttpClient(transport ?? new HttpClientHandler()) { Timeout = TimeSpan.FromSeconds(45) };
        client.DefaultRequestHeaders.UserAgent.ParseAdd("StrongholdAssistant/" + CurrentVersion);
        await using (var output = new FileStream(temp, FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.None, 131072, true))
        {
            if (output.Length > release.Size) output.SetLength(0);
            output.Position = output.Length;
            int last = -1, retries = 0;
            byte[] buffer = new byte[131072];
            while (output.Position < release.Size)
            {
                token.ThrowIfCancellationRequested();
                try
                {
                    using var timeout = CancellationTokenSource.CreateLinkedTokenSource(token);
                    using var request = new HttpRequestMessage(HttpMethod.Get, release.DownloadUrl);
                    if (output.Position > 0)
                        request.Headers.Range = new RangeHeaderValue(output.Position, null);
                    using var response = await client.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, timeout.Token);
                    response.EnsureSuccessStatusCode();
                    if (response.StatusCode == HttpStatusCode.PartialContent)
                    {
                        var range = response.Content.Headers.ContentRange;
                        if (range?.From != output.Position || range.Length != release.Size)
                            throw new InvalidDataException("服务器返回的分段范围不匹配");
                    }
                    else if (output.Position > 0)
                    {
                        output.SetLength(0);
                        output.Position = 0;
                    }
                    await using var input = await response.Content.ReadAsStreamAsync(timeout.Token);
                    while (output.Position < release.Size)
                    {
                        timeout.CancelAfter(TimeSpan.FromSeconds(45));
                        var count = await input.ReadAsync(buffer, timeout.Token);
                        if (count == 0) throw new EndOfStreamException("下载提前中断");
                        if (output.Position + count > release.Size) throw new InvalidDataException("下载大小异常");
                        await output.WriteAsync(buffer.AsMemory(0, count), token);
                        int percent = (int)(output.Position * 100 / release.Size);
                        if (percent != last) progress.Report(last = percent);
                    }
                }
                catch (Exception ex) when (!token.IsCancellationRequested && retries < 3 &&
                    ex is IOException or HttpRequestException or OperationCanceledException)
                {
                    await Task.Delay(TimeSpan.FromSeconds(1 << retries++), token);
                }
            }
            output.Position = 0;
            var digest = await System.Security.Cryptography.SHA256.HashDataAsync(output, token);
            if (Convert.ToHexString(digest) != release.Hash)
            {
                output.SetLength(0);
                throw new InvalidDataException("SHA-256 校验失败，已清除错误数据");
            }
        }
        token.ThrowIfCancellationRequested();
        File.Move(temp, path, true);
    }
}
