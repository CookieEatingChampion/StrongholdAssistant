using System.Diagnostics;
using System.IO.Compression;
using System.Reflection;
using System.Security.Cryptography;
using System.Text.Json;

namespace StrongholdAssistant.Desktop;

internal static class DesktopInstaller
{
    const string Exe = "StrongholdAssistant.exe";
    const string Dll = "StrongholdAssistant.Desktop.dll";
    const string Cache = ".stronghold-updates";
    internal static string Root => AppContext.BaseDirectory;
    internal static string Folder => Path.Combine(Root, Cache);
    internal static bool Supported => OperatingSystem.IsWindows() &&
        string.Equals(Environment.ProcessPath, Path.Combine(Root, Exe), StringComparison.OrdinalIgnoreCase)
        && File.Exists(Path.Combine(Root, "backend", "StrongholdWorker.exe"));

    internal static FileStream Verified(string path, string hash)
    {
        var file = File.OpenRead(path);
        try
        {
            if (!Convert.ToHexString(SHA256.HashData(file)).Equals(hash, StringComparison.OrdinalIgnoreCase))
                throw new InvalidDataException("安装包 SHA-256 校验失败");
            file.Position = 0;
            return file;
        }
        catch { file.Dispose(); throw; }
    }

    // The helper runs from an isolated copy of the current runtime, never from the download.
    internal static void Start(DesktopRelease release, bool restart)
    {
        if (!Supported || release.Version <= DesktopUpdate.CurrentVersion)
            throw new InvalidOperationException("仅支持正式桌面包升级");
        var work = Path.Combine(Folder, Guid.NewGuid().ToString("N"));
        Directory.CreateDirectory(work);
        try
        {
            foreach (var path in Directory.EnumerateFiles(Root))
                if (Path.GetFileName(path) == Exe || Path.GetExtension(path) is ".dll" or ".json")
                    File.Copy(path, Path.Combine(work, Path.GetFileName(path)));
            var start = new ProcessStartInfo(Path.Combine(work, Exe)) { WorkingDirectory = work };
            foreach (var arg in new[] { "--apply-update", Environment.ProcessId.ToString(), release.Tag,
                         release.Hash, restart ? "restart" : "exit" })
                start.ArgumentList.Add(arg);
            using var helper = Process.Start(start) ?? throw new IOException("更新程序启动失败");
        }
        catch { Directory.Delete(work, true); throw; }
    }

    internal static void Apply(string[] args)
    {
        var work = new DirectoryInfo(Root);
        if (args.Length != 5 || !Guid.TryParseExact(work.Name, "N", out _) ||
            work.Parent?.Name != Cache || work.Parent.Parent is not { } root ||
            !int.TryParse(args[1], out int pid) || args[3].Length != 64 || !args[3].All(Uri.IsHexDigit)
            || !Version.TryParse(args[2].TrimStart('v'), out var version) || version <= DesktopUpdate.CurrentVersion)
            return;
        var folder = work.Parent.FullName;
        var archive = Path.Combine(folder, args[3] + ".zip");
        var destination = root.FullName;
        var result = Path.Combine(folder, "result.txt");
        bool exited = false;
        void Launch()
        {
            using var app = Process.Start(new ProcessStartInfo(Path.Combine(destination, Exe))
                { WorkingDirectory = destination }) ?? throw new IOException("重启失败");
        }
        try
        {
            try
            {
                using var parent = Process.GetProcessById(pid);
                if (!parent.WaitForExit(45000)) throw new IOException("原工作台仍在运行");
            }
            catch (ArgumentException) { /* already closed */ }
            exited = true;
            using (var file = Verified(archive, args[3]))
            {
                var stage = Path.Combine(work.FullName, "stage");
                var removed = Extract(file, stage, version, destination);
                Replace(stage, destination, Path.Combine(work.FullName, "backup"), () =>
                {
                    File.WriteAllText(result, $"更新至 {args[2]}，安装完成");
                    if (args[4] == "restart") Launch();
                }, removed);
            }
        }
        catch (Exception error)
        {
            File.WriteAllText(result, $"更新失败 · {error.Message} · 详情见 {work.FullName}");
            File.WriteAllText(Path.Combine(work.FullName, "error.txt"), error.ToString());
            if (exited && args[4] == "restart" && error is not AggregateException)
                try { Launch(); } catch (Exception retry) { File.AppendAllText(result, retry.Message); }
            return;
        }
        // Cleanup errors must not roll back an already running update or launch a second copy.
        try
        {
            File.WriteAllText(Path.Combine(work.FullName, "completed"), "");
            File.Delete(archive);
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException) { }
    }

    internal sealed record Delta(string Base, string Target, Dictionary<string, string> Keep,
        Dictionary<string, string> Removed);

    internal static void CheckPath(string relative)
    {
        var parts = relative.Split('/');
        if (relative.Contains('\\') || parts.Any(p => p.Length == 0 || p.EndsWith('.') || p.EndsWith(' ') ||
            p.IndexOfAny(Path.GetInvalidFileNameChars()) >= 0) ||
            parts[0].Equals("config", StringComparison.OrdinalIgnoreCase) ||
            parts[0].Equals(Cache, StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("安装包包含不允许的路径");
    }

    internal static string LivePath(string root, string relative)
    {
        var path = root;
        foreach (var part in relative.Split('/'))
        {
            path = Path.Combine(path, part);
            if ((Directory.Exists(path) || File.Exists(path)) &&
                File.GetAttributes(path).HasFlag(FileAttributes.ReparsePoint))
                throw new InvalidDataException("安装路径包含重定向");
        }
        return path;
    }

    internal static Delta CheckDelta(ZipArchive zip, string root, Version expected, CancellationToken token)
    {
        var entry = zip.GetEntry("delta.json");
        if (entry == null || entry.Length > 8 * 1024 * 1024)
            throw new InvalidDataException("增量清单缺失或过大");
        using var input = entry.Open();
        var delta = JsonSerializer.Deserialize<Delta>(input);
        if (delta?.Base != "v" + DesktopUpdate.CurrentVersion.ToString(3) ||
            delta.Target != "v" + expected.ToString(3) || delta.Keep == null || delta.Removed == null ||
            delta.Keep.Count + delta.Removed.Count > 50000)
            throw new InvalidDataException("增量清单版本不匹配");
        var paths = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (var (relative, hash) in delta.Keep.Concat(delta.Removed))
        {
            token.ThrowIfCancellationRequested();
            CheckPath(relative);
            if (!paths.Add(relative) || hash is not { Length: 64 } || !hash.All(Uri.IsHexDigit))
                throw new InvalidDataException("增量清单条目无效");
            var path = LivePath(root, relative);
            if (delta.Keep.ContainsKey(relative))
            {
                using var verified = Verified(path, hash);
            }
        }
        const string prefix = "StrongholdAssistant/";
        foreach (var item in zip.Entries)
        {
            if (item == entry) continue;
            var name = item.FullName.Replace('\\', '/');
            if (!name.StartsWith(prefix, StringComparison.Ordinal) || !paths.Add(name[prefix.Length..]))
                throw new InvalidDataException("增量包目录冲突");
            CheckPath(name[prefix.Length..]);
        }
        return delta;
    }

    internal static Dictionary<string, string>? Extract(Stream file, string stage, Version expected, string? root = null)
    {
        using var zip = new ZipArchive(file, ZipArchiveMode.Read, true);
        if (zip.Entries.Count > 25000 || zip.Entries.Sum(e => e.Length) > 3L * 1024 * 1024 * 1024)
            throw new InvalidDataException("安装包超出大小限制");
        var delta = root != null && zip.GetEntry("delta.json") != null
            ? CheckDelta(zip, root, expected, default) : null;
        const string prefix = "StrongholdAssistant/";
        foreach (var entry in zip.Entries)
        {
            if (delta != null && entry.FullName == "delta.json") continue;
            var name = entry.FullName.Replace('\\', '/');
            if (!name.StartsWith(prefix, StringComparison.Ordinal)) throw new InvalidDataException("安装包目录错误");
            var relative = name[prefix.Length..].TrimEnd('/');
            if (relative == "") continue;
            CheckPath(relative);
            if (name.EndsWith('/')) continue;
            var target = Path.Combine(stage, relative);
            Directory.CreateDirectory(Path.GetDirectoryName(target)!);
            entry.ExtractToFile(target);
        }
        string Resolve(string name) => Path.Combine(delta?.Keep.ContainsKey(name) == true ? root! : stage, name);
        foreach (var path in new[] { Exe, Dll, "coreclr.dll", "backend/StrongholdWorker.exe",
                     "backend/_internal/maa/bin/MaaFramework.dll" })
            if (!File.Exists(Resolve(path))) throw new InvalidDataException($"安装包缺少 {path}");
        if (AssemblyName.GetAssemblyName(Resolve(Dll)).Version?.ToString(3) != expected.ToString(3))
            throw new InvalidDataException("安装包与发布版本不一致");
        return delta?.Removed;
    }

    internal static void Replace(string stage, string root, string backup, Action finish,
        Dictionary<string, string>? removed = null)
    {
        var changes = new Stack<(string Target, string? Old)>();
        try
        {
            foreach (var file in Directory.EnumerateFiles(stage, "*", SearchOption.AllDirectories))
            {
                var relative = Path.GetRelativePath(stage, file);
                var target = Path.Combine(root, relative);
                var dir = Path.GetDirectoryName(target)!;
                for (var parent = new DirectoryInfo(dir); parent != null; parent = parent.Parent)
                {
                    if (parent.Exists && parent.Attributes.HasFlag(FileAttributes.ReparsePoint))
                        throw new IOException("安装路径包含重定向目录");
                    if (parent.FullName.Equals(Path.TrimEndingDirectorySeparator(root), StringComparison.OrdinalIgnoreCase)) break;
                }
                Directory.CreateDirectory(dir);
                if (File.Exists(target))
                {
                    var old = Path.Combine(backup, relative);
                    Directory.CreateDirectory(Path.GetDirectoryName(old)!);
                    File.Replace(file, target, old);
                    changes.Push((target, old));
                }
                else
                {
                    File.Move(file, target);
                    changes.Push((target, null));
                }
            }
            // Only retire a previous release file if it still has its original content.
            if (removed != null)
            foreach (var (relative, hash) in removed)
            {
                CheckPath(relative);
                var target = LivePath(root, relative);
                if (!File.Exists(target)) continue;
                using (var file = File.OpenRead(target))
                    if (Convert.ToHexString(SHA256.HashData(file)) != hash) continue;
                var old = Path.Combine(backup, relative);
                Directory.CreateDirectory(Path.GetDirectoryName(old)!);
                File.Move(target, old);
                changes.Push((target, old));
            }
            finish();
        }
        catch (Exception error)
        {
            List<Exception> failures = [error];
            foreach (var (target, old) in changes)
            {
                try
                {
                    if (old == null) File.Delete(target);
                    else File.Move(old, target, true);
                }
                catch (Exception restore) { failures.Add(restore); }
            }
            if (failures.Count > 1) throw new AggregateException($"回退未完成，备份位于 {backup}", failures);
            throw;
        }
    }
}
