using System.IO.Compression;
using System.Security.Cryptography;
using StrongholdAssistant.Desktop;
var root = Path.Combine(Path.GetTempPath(), "StrongholdTest-" + Guid.NewGuid().ToString("N"));
Directory.CreateDirectory(root);
try
{
    var live = Path.Combine(root, "live");
    var stage = Path.Combine(root, "stage");
    var backup = Path.Combine(root, "backup");
    Directory.CreateDirectory(Path.Combine(live, "config"));
    Directory.CreateDirectory(stage);
    var config = Path.Combine(live, "config", "settings.ini");
    File.WriteAllText(config, "preferences");
    var old = Path.Combine(live,"app");
    File.WriteAllText(old, "old");
    File.WriteAllText(Path.Combine(stage, "app"), "new");
    File.WriteAllText(Path.Combine(stage, "extra"), "extra");
    try { DesktopInstaller.Replace(stage, live, backup, () => throw new IOException("test")); throw new Exception(); }
    catch (IOException e) when (e.Message == "test") { }
    if (File.ReadAllText(old) != "old" || File.Exists(Path.Combine(live, "extra"))) throw new Exception("rollback");
    File.WriteAllText(Path.Combine(stage, "app"), "new");
    using (File.Open(old, FileMode.Open, FileAccess.Read, FileShare.None))
    {
        try { DesktopInstaller.Replace(stage, live, backup, () => {}); throw new Exception("locked"); }
        catch (IOException) {}
    }
    DesktopInstaller.Replace(stage, live, backup, () => {});
    if (File.ReadAllText(old) != "new" || File.ReadAllText(config) != "preferences") throw new Exception("install");
    try { using var bad = DesktopInstaller.Verified(old, new string('0',64)); throw new Exception("digest"); }
    catch (InvalidDataException) {}
    foreach (var name in new [] {"../outside", "config/settings.ini", "backend/../../external", "C:/unsafe"})
    {
        using var mem = new MemoryStream();
        using (var z = new ZipArchive(mem, ZipArchiveMode.Create, true)) z.CreateEntry("StrongholdAssistant/" + name);
        mem.Position = 0;
        try { DesktopInstaller.Extract(mem, stage, new Version(1,0,3)); throw new Exception("unsafe"); }
        catch (InvalidDataException e) when(e.Message.Contains("路径")) {}
    }
    Console.WriteLine("PASS rollback, locked target, install, config, digest, unsafe zip");
    var bytes = Guid.NewGuid().ToByteArray();
    var hash = Convert.ToHexString(SHA256.HashData(bytes));
    var releaseStub = new DesktopRelease(new Version(1, 1, 0), "v1.1.0",
        new Uri("https://example.invalid/update"), hash, bytes.Length);
    Directory.CreateDirectory(DesktopInstaller.Folder);
    var nameOnDisk = Path.Combine(DesktopInstaller.Folder, hash + ".zip");
    File.WriteAllBytes(nameOnDisk + ".part", bytes[..5]);
    await DesktopUpdate.DownloadAsync(releaseStub, new Progress<int>(), default, new Resume(bytes));
    if (!File.ReadAllBytes(nameOnDisk).SequenceEqual(bytes)) throw new Exception("resume");
    File.Delete(nameOnDisk);
    Console.WriteLine("PASS HTTP range resume");
    if (args.Contains("--release"))
    {
        var release = await DesktopUpdate.CheckAsync() ?? throw new Exception("no release");
        Console.WriteLine(release.Tag);
        await DesktopUpdate.DownloadAsync(release, new Progress<int>(p => { if (p%25==0) Console.WriteLine(p); }), default);
        using var package = DesktopInstaller.Verified(Path.Combine(DesktopInstaller.Folder,release.Hash+".zip"),release.Hash);
        DesktopInstaller.Extract(package, stage, release.Version);
        Console.WriteLine("PASS release digest, archive, version");
    }
}
finally { Directory.Delete(root,true); }

sealed class Resume(byte[] data) : HttpMessageHandler
{
    protected override Task<HttpResponseMessage> SendAsync(HttpRequestMessage request, CancellationToken token)
    {
        if (request.Headers.Range?.Ranges.Single().From != 5) throw new Exception("range offset");
        var content = new ByteArrayContent(data[5..]);
        content.Headers.ContentRange = new System.Net.Http.Headers.ContentRangeHeaderValue(5, data.Length-1, data.Length);
        return Task.FromResult(new HttpResponseMessage(System.Net.HttpStatusCode.PartialContent) { Content = content });
    }
}

namespace StrongholdAssistant.Desktop { internal class App {} }
