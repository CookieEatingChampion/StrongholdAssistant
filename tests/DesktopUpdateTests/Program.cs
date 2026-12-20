using System.IO.Compression;
using System.Security.Cryptography;
using System.Text.Json;
using StrongholdAssistant.Desktop;
var root = Path.Combine(Path.GetTempPath(), "StrongholdTest-" + Guid.NewGuid().ToString("N"));
Directory.CreateDirectory(root);
try
{
    await ManifestTests.Run(root);
    await IndexTests.Run(root);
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
    const string prefix = "StrongholdAssistant-Desktop-win-x86_64-";
    var target = new Version(1, 0, 1);
    var from = DesktopUpdate.CurrentVersion.ToString(3);
    var unchanged = Path.Combine(live, "same");
    File.WriteAllBytes(unchanged, bytes);
    var retired = Path.Combine(live, "obsolete");
    File.WriteAllBytes(retired, bytes);
    using var patch = new MemoryStream();
    using (var z = new ZipArchive(patch, ZipArchiveMode.Create, true))
    using (var output = z.CreateEntry("delta.json").Open())
        JsonSerializer.Serialize(output, new { Base = "v" + from, Target = "v1.0.1",
            Keep = new { same = hash }, Removed = new { obsolete = hash, app = hash } });
    patch.Position = 0;
    using (var zip = new ZipArchive(patch, ZipArchiveMode.Read, true))
    {
        var info = DesktopInstaller.CheckDelta(zip, live, target, default);
        File.WriteAllText(unchanged, "changed");
        try { DesktopInstaller.CheckDelta(zip, live, target, default); throw new Exception("bad base accepted"); }
        catch (InvalidDataException) {}
        try { DesktopInstaller.Replace(stage,live,backup, () => throw new IOException("fail"),info.Removed); }
        catch (IOException e) when (e.Message == "fail") {}
        if (!File.Exists(retired)) throw new Exception("failed to restore retired file");
        DesktopInstaller.Replace(stage,live,backup, () => {}, info.Removed);
        if (File.Exists(retired) || File.ReadAllText(old) != "new") throw new Exception("unsafe retirement");
    }
    object Asset(string name, long size, string sha) => new { name, size, digest = "sha256:" + sha,
        browser_download_url = "https://github.com/CookieEatingChampion/StrongholdAssistant/releases/download/v1.0.1/" + name };
    var patchBytes = patch.ToArray();
    var patchHash = Convert.ToHexString(SHA256.HashData(patchBytes));
    var metadata = JsonSerializer.SerializeToElement(new { assets = new[] {
        Asset(prefix+"v1.0.1.zip", 10000, hash),
        Asset(prefix+"v"+from+"-to-v1.0.1.zip", patchBytes.Length, patchHash) } });
    var selected = DesktopUpdate.Select(metadata, target, "v1.0.1", DesktopUpdate.CurrentVersion);
    if (selected.Patch?.Hash != patchHash || DesktopUpdate.Select(metadata, target, "v1.0.1", new Version(0,9,0)).Patch != null)
        throw new Exception("wrong patch selection");
    var patchPath = Path.Combine(DesktopInstaller.Folder, patchHash + ".zip");
    File.WriteAllBytes(patchPath, patchBytes);
    File.WriteAllBytes(nameOnDisk, bytes);
    bool fallback = false;
    var ready = await DesktopUpdate.PrepareAsync(selected,new Progress<int>(),default,() => fallback = true);
    if (!fallback || ready.Hash != hash) throw new Exception("missing file fallback");
    File.Delete(patchPath);
    File.Delete(nameOnDisk);
    Console.WriteLine("PASS delta selection, base check, fallback, retirement and rollback");
    if (args is ["--delta", var previous, var changes, var full])
    {
        var install = Path.Combine(root, "upgrade");
        ZipFile.ExtractToDirectory(previous, install);
        var appDir = Path.Combine(install, "StrongholdAssistant");
        var deltaStage = Path.Combine(root,"patch");
        using var file = File.OpenRead(changes);
        var remove = DesktopInstaller.Extract(file,deltaStage,target,appDir);
        DesktopInstaller.Replace(deltaStage,appDir,Path.Combine(root,"restore"),() => {},remove);
        using var expected = ZipFile.OpenRead(full);
        foreach (var entry in expected.Entries.Where(e => e.Name != ""))
        {
            using var stream = entry.Open();
            using var actual = File.OpenRead(Path.Combine(install,entry.FullName));
            if (!SHA256.HashData(stream).SequenceEqual(SHA256.HashData(actual))) throw new Exception(entry.FullName);
        }
        if (Directory.GetFiles(appDir,"*",SearchOption.AllDirectories).Length != expected.Entries.Count(e => e.Name != ""))
            throw new Exception("stale files");
        Console.WriteLine("PASS upgraded directory matches full archive");
    }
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
