using System.IO.Compression;
using System.Net;
using System.Net.Http.Headers;
using System.Security.Cryptography;
using System.Text.Json;
using StrongholdAssistant.Desktop;

static class IndexTests
{
    sealed class Ranges(byte[] data, string mode) : HttpMessageHandler
    {
        internal int Bytes;
        protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
        {
            var range = request.Headers.Range!.Ranges.Single();
            int start = (int)range.From!, end = (int)range.To!;
            var slice = data[start..(end + 1)];
            if (mode == "corrupt") slice[0] ^= 255;
            Bytes += slice.Length;
            var content = new ByteArrayContent(slice);
            content.Headers.ContentRange = new ContentRangeHeaderValue(start, end, data.Length);
            return Task.FromResult(new HttpResponseMessage(mode == "ignored" ? HttpStatusCode.OK :
                HttpStatusCode.PartialContent) { Content = content });
        }
    }

    internal static async Task Run(string root)
    {
        var live = Directory.CreateDirectory(Path.Combine(root, "indexed")).FullName;
        var model = RandomNumberGenerator.GetBytes(200000);
        File.WriteAllBytes(Path.Combine(live, "model"), model);
        File.WriteAllText(Path.Combine(live, "app"), "old");
        File.WriteAllText(Path.Combine(live, "desktop-files.json"),
            JsonSerializer.Serialize(new { retired = new string('A', 64) }));
        var path = Path.Combine(root, "package.zip");
        using (var zip = ZipFile.Open(path, ZipArchiveMode.Create))
        {
            using (var entry = zip.CreateEntry("StrongholdAssistant/model").Open()) entry.Write(model);
            using (var entry = zip.CreateEntry("StrongholdAssistant/app", CompressionLevel.NoCompression).Open())
                entry.Write("new"u8);
            using (var entry = zip.CreateEntry("StrongholdAssistant/added").Open()) entry.Write(new byte[10000]);
        }
        var start = new System.Diagnostics.ProcessStartInfo("python")
        {
            UseShellExecute = false, CreateNoWindow = true,
            ArgumentList = { "tools/desktop_index.py", path }
        };
        using var process = System.Diagnostics.Process.Start(start)!;
        await process.WaitForExitAsync();
        if (process.ExitCode != 0) throw new Exception("indexer");
        var raw = File.ReadAllBytes(path);
        var full = new DesktopRelease(new Version(9,0,1), "v9.0.1", new Uri("https://example.invalid/app"),
            Convert.ToHexString(SHA256.HashData(raw)), raw.Length);
        foreach (var mode in new[] { "ignored", "corrupt", "ok" })
        {
            var handler = new Ranges(raw, mode);
            using var client = new HttpClient(handler);
            using var index = File.OpenRead(Path.Combine(root, "desktop-index.json"));
            DesktopRelease result;
            try
            {
                result = await DesktopUpdate.BuildIndexedAsync(full, index, live, client, new Progress<int>(), default);
                if (mode != "ok") throw new Exception("accepted invalid range");
            }
            catch (InvalidDataException) when (mode != "ok") { continue; }
            using var patch = DesktopInstaller.Verified(Path.Combine(live, ".stronghold-updates", result.Hash + ".zip"), result.Hash);
            using var zip = new ZipArchive(patch);
            var delta = DesktopInstaller.CheckDelta(zip, live, full.Version, default);
            if (handler.Bytes >= 4096 || !delta.Keep.ContainsKey("model") || !delta.Removed.ContainsKey("retired") ||
                zip.GetEntry("StrongholdAssistant/added")?.Length != 10000 ||
                zip.GetEntry("StrongholdAssistant/app")?.Length != 3) throw new Exception("index delta");
        }
        Console.WriteLine("PASS Python ZIP index -> .NET ranges, reuse, retirement, ignored ranges and corruption");
    }
}
