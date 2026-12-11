using System.Net;
using System.Net.Http.Headers;
using System.Text.Json;

namespace StrongholdAssistant.Desktop;

internal sealed record DesktopRelease(Version Version, string Tag, Uri DownloadUrl);

internal static class DesktopUpdate
{
    private const string LatestRelease =
        "https://api.github.com/repos/CookieEatingChampion/StrongholdAssistant/releases/latest";

    internal static Version CurrentVersion => typeof(App).Assembly.GetName().Version ?? new Version(0, 0);

    internal static async Task<DesktopRelease?> CheckAsync()
    {
        using var client = new HttpClient { Timeout = TimeSpan.FromSeconds(15) };
        using var request = new HttpRequestMessage(HttpMethod.Get, LatestRelease);
        request.Headers.UserAgent.Add(new ProductInfoHeaderValue("StrongholdAssistant", CurrentVersion.ToString()));
        request.Headers.Accept.Add(new MediaTypeWithQualityHeaderValue("application/vnd.github+json"));
        using var response = await client.SendAsync(request, HttpCompletionOption.ResponseHeadersRead);
        if (response.StatusCode == HttpStatusCode.NotFound)
            return null;
        response.EnsureSuccessStatusCode();
        using var document = JsonDocument.Parse(await response.Content.ReadAsStreamAsync());
        var release = document.RootElement;
        var tag = release.GetProperty("tag_name").GetString() ?? "";
        if (!tag.StartsWith('v') || !Version.TryParse(tag[1..], out var version))
            throw new InvalidOperationException("发布版本号格式不正确");
        var archive = $"StrongholdAssistant-Desktop-win-x86_64-{tag}.zip";
        foreach (var asset in release.GetProperty("assets").EnumerateArray())
        {
            if (asset.GetProperty("name").GetString() != archive)
                continue;
            var address = asset.GetProperty("browser_download_url").GetString();
            if (Uri.TryCreate(address, UriKind.Absolute, out var url) &&
                url.Scheme == Uri.UriSchemeHttps && url.Host == "github.com")
                return new DesktopRelease(version, tag, url);
        }
        throw new InvalidOperationException($"{tag} 尚无 Windows 桌面版下载包，请稍后重试");
    }
}
