using System.Net;
using System.Security.Cryptography;
using System.Text.Json;
using StrongholdAssistant.Desktop;

static class ManifestTests
{
    sealed class Mock(Func<Uri,HttpResponseMessage> respond) : HttpMessageHandler
    {
        public int Calls;
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            Calls++;
            return Task.FromResult(respond(request.RequestUri!));
        }
    }

    internal static async Task Run(string root)
    {
        using var key = ECDsa.Create(ECCurve.NamedCurves.nistP256);
        string pub = key.ExportSubjectPublicKeyInfoPem();
        // Exercise the actual CI signer with disposable keys and packages, never the publisher key.
        if (File.Exists("tools/sign_update.mjs"))
        {
            var tools = Directory.CreateDirectory(Path.Combine(root, "tools"));
            var desktop = Directory.CreateDirectory(Path.Combine(root, "desktop"));
            var assets = Directory.CreateDirectory(Path.Combine(root, "release-assets"));
            var script = Path.Combine(tools.FullName, "sign_update.mjs");
            File.Copy("tools/sign_update.mjs", script);
            File.WriteAllText(Path.Combine(desktop.FullName, "update-public.pem"), pub);
            var prefix = Path.Combine(assets.FullName,"StrongholdAssistant-Desktop-win-x86_64-");
            File.WriteAllBytes(prefix + "v9.0.1.zip", new byte[1024]);
            File.WriteAllBytes(prefix + $"v{DesktopUpdate.CurrentVersion.ToString(3)}-to-v9.0.1.zip", new byte[64]);
            var start = new System.Diagnostics.ProcessStartInfo("node")
            {
                UseShellExecute = false, CreateNoWindow = true,
                ArgumentList = { script, assets.FullName, "v9.0.1" }
            };
            start.Environment["DESKTOP_UPDATE_SIGNING_KEY"] = key.ExportPkcs8PrivateKeyPem();
            using var child = System.Diagnostics.Process.Start(start)!;
            await child.WaitForExitAsync();
            if (child.ExitCode != 0) throw new Exception("signer");
            var signed = DesktopUpdate.Verify(File.ReadAllText(Path.Combine(assets.FullName,"latest.json")),pub);
            if (signed.Size != 1024 || signed.Patch?.Size != 64) throw new Exception("signed delta");
            File.WriteAllBytes(Path.Combine(assets.FullName, "desktop-index.json"), new byte[512]);
            using var indexed = System.Diagnostics.Process.Start(start)!;
            await indexed.WaitForExitAsync();
            var latest = DesktopUpdate.Verify(File.ReadAllText(Path.Combine(assets.FullName,"latest.json")),pub);
            if (indexed.ExitCode != 0 || latest.Index?.Size != 512 || latest.Patch != null)
                throw new Exception("signed index");
            Console.WriteLine("PASS Node release signer to .NET full, delta and file index verification");
        }
        string Sign(string tag, bool corrupt = false)
        {
            var name = $"StrongholdAssistant-Desktop-win-x86_64-{tag}.zip";
            var data = JsonSerializer.SerializeToUtf8Bytes(new {schema = 1, tag_name = tag, assets = new[] {
                new { name, size = 42, digest = "sha256:" + new string('0',64),
                    browser_download_url = $"https://github.com/CookieEatingChampion/StrongholdAssistant/releases/download/{tag}/{name}" }
            }});
            var sig = key.SignData(data, HashAlgorithmName.SHA256, DSASignatureFormat.Rfc3279DerSequence);
            if (corrupt) data[2] ^= 1;
            return JsonSerializer.Serialize(new {payload = data, signature = sig});
        }
        var valid = Sign("v9.0.1");
        var bad = Sign("v9.0.1", true);
        try { DesktopUpdate.Verify(valid); throw new Exception("accepted untrusted key"); }
        catch (InvalidDataException) { }
        HttpResponseMessage Ok(string s) => new(HttpStatusCode.OK) { Content = new StringContent(s) };
        var fallback = new Mock(u => Ok(u.Host == "github.com" ? valid : bad));
        var check = await DesktopUpdate.ProbeAsync(new(), "auto","system",false, default, fallback,pub);
        if (check.Release?.Tag != "v9.0.1" || fallback.Calls != 2 || check.Cache.LastSource != "Release")
            throw new Exception(check.Detail);
        var file = Path.Combine(root,"cache.json");
        check.Cache.Save(file);
        var cache = UpdateCache.Load(file);
        if (cache.Next(6) <= DateTimeOffset.UtcNow.AddHours(5) || cache.Envelope != valid) throw new Exception("cache");
        foreach (string broken in new[] {bad, Sign("v9.0.0"), "{}", "not json"})
        {
            var rejected = await DesktopUpdate.ProbeAsync(cache, "auto","direct",false, default,new Mock(_ => Ok(broken)),pub);
            if (rejected.Release != null || rejected.Cache.Envelope != valid) throw new Exception("downgrade");
        }
        var api = new Mock(u => u.Host == "api.github.com" ? Ok("{\"tag_name\":\"v9.0.1\"}") : Ok(valid));
        var diagnostic = await DesktopUpdate.ProbeAsync(cache, "Release", "system",true, default,api,pub);
        if (api.Calls != 4 || !diagnostic.Detail.Contains("API v9.0.1")) throw new Exception(diagnostic.Detail);
        var rate = new Mock(_ => new HttpResponseMessage(HttpStatusCode.TooManyRequests));
        var blocked = await DesktopUpdate.ProbeAsync(cache, "API","system",false,default,rate,pub);
        var retry = await DesktopUpdate.ProbeAsync(blocked.Cache, "API","system",false,default,
            new Mock(_ => throw new Exception("cooldown ignored")),pub);
        if (retry.Cache.Retry <= blocked.Cache.Retry || !retry.Detail.Contains("限流")) throw new Exception("backoff");
        using var direct = DesktopUpdate.Handler("direct");
        using var socks = DesktopUpdate.Handler("socks5://127.0.0.1:1080");
        if (direct.UseProxy || socks.Proxy == null) throw new Exception("proxy");
        try { DesktopUpdate.Handler("http://user:pass@localhost:77"); throw new Exception("password"); }
        catch (ArgumentException) { }
        Console.WriteLine("PASS signature, fallback, replay, cache, API cooldown, diagnostic, proxy");
    }
}
