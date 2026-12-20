using System.IO.Compression;
using System.Net;
using System.Net.Http.Headers;
using System.Security.Cryptography;
using System.Text.Json;

namespace StrongholdAssistant.Desktop;

internal static partial class DesktopUpdate
{
    internal sealed record IndexedFile(string Name, string Hash, long Offset, int Packed, long Size, int Method)
    {
        internal long End => Offset + Packed;
    }
    internal sealed record FileIndex(string Archive, IndexedFile[] Files);

    // The signed manifest authenticates the index. Each decompressed file is checked independently.
    internal static async Task<DesktopRelease> BuildIndexedAsync(DesktopRelease full, Stream input, string root,
        HttpClient client, IProgress<int> progress, CancellationToken token)
    {
        var index = JsonSerializer.Deserialize<FileIndex>(input);
        if (index?.Archive != full.Hash || index.Files is not { Length: > 0 and <= 25000 })
            throw new InvalidDataException("文件索引与完整包不匹配");
        var names = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        var keep = new Dictionary<string, string>();
        var groups = new List<List<IndexedFile>>();
        long end = 0, total = 0;
        foreach (var f in index.Files)
        {
            token.ThrowIfCancellationRequested();
            if (f == null || string.IsNullOrEmpty(f.Name) || !names.Add(f.Name) ||
                f.Hash is not { Length: 64 } || !f.Hash.All(Uri.IsHexDigit) ||
                f.Method is not (0 or 8) || f.Offset < end || f.Packed is < 0 or > 134217728 ||
                f.Offset > full.Size - f.Packed || f.Size is < 0 or > 3221225472L ||
                (total += f.Size) > 3221225472L)
                throw new InvalidDataException("文件索引条目无效");
            end = f.End;
            DesktopInstaller.CheckPath(f.Name);
            var path = DesktopInstaller.LivePath(root, f.Name);
            if (File.Exists(path) && new FileInfo(path).Length == f.Size)
            {
                using var source = File.OpenRead(path);
                if (Convert.ToHexString(await SHA256.HashDataAsync(source, token)) == f.Hash)
                {
                    keep.Add(f.Name, f.Hash);
                    continue;
                }
            }
            // Merge nearby entries to avoid one round trip per small file.
            if (groups.Count == 0 || f.Offset - groups[^1][^1].End > 32768 ||
                f.End - groups[^1][0].Offset > 8388608)
                groups.Add([]);
            groups[^1].Add(f);
        }
        long bytes = groups.Sum(g => g[^1].End - g[0].Offset);
        if (bytes >= full.Size * 95 / 100 || groups.Count > 128)
            throw new InvalidDataException("完整包更适合本次更新");

        var removed = new Dictionary<string, string>();
        var inventory = DesktopInstaller.LivePath(root, "desktop-files.json");
        if (File.Exists(inventory) && new FileInfo(inventory).Length <= 8388608)
        {
            using var previous = File.OpenRead(inventory);
            foreach (var (name, hash) in JsonSerializer.Deserialize<Dictionary<string, string>>(previous) ?? [])
                if (!names.Contains(name)) removed.Add(name, hash);
        }
        var folder = Path.Combine(root, ".stronghold-updates");
        Directory.CreateDirectory(folder);
        var temp = Path.Combine(folder, Guid.NewGuid().ToString("N") + ".tmp");
        try
        {
            string digest;
            long size;
            using (var output = File.Create(temp))
            {
                using (var zip = new ZipArchive(output, ZipArchiveMode.Create, true))
                {
                    using (var manifest = zip.CreateEntry("delta.json").Open())
                        JsonSerializer.Serialize(manifest, new DesktopInstaller.Delta(
                            "v" + CurrentVersion.ToString(3), full.Tag, keep, removed));
                    long done = 0;
                    foreach (var group in groups)
                    {
                        var start = group[0].Offset;
                        var length = (int)(group[^1].End - start);
                        var buffer = new byte[length];
                        if (length > 0)
                            await FetchRangeAsync(client, full, start, buffer, token);
                        foreach (var f in group)
                        {
                            token.ThrowIfCancellationRequested();
                            using var packed = new MemoryStream(buffer, (int)(f.Offset - start), f.Packed, false);
                            using var deflate = f.Method == 8 ? new DeflateStream(packed, CompressionMode.Decompress) : null;
                            using var file = zip.CreateEntry("StrongholdAssistant/" + f.Name, CompressionLevel.NoCompression).Open();
                            CopyVerified(deflate ?? (Stream)packed, file, f, token);
                        }
                        done += length;
                        progress.Report((int)(done * 100 / Math.Max(1, bytes)));
                    }
                }
                output.Position = 0;
                digest = Convert.ToHexString(await SHA256.HashDataAsync(output, token));
                size = output.Length;
                output.Position = 0;
                using var check = new ZipArchive(output, ZipArchiveMode.Read, true);
                DesktopInstaller.CheckDelta(check, root, full.Version, token);
            }
            token.ThrowIfCancellationRequested();
            File.Move(temp, Path.Combine(folder, digest + ".zip"), true);
            progress.Report(100);
            return full with { Hash = digest, Size = size, Index = null };
        }
        finally { File.Delete(temp); }
    }

    private static void CopyVerified(Stream source, Stream destination, IndexedFile f, CancellationToken token)
    {
        using var hash = IncrementalHash.CreateHash(HashAlgorithmName.SHA256);
        Span<byte> buffer = stackalloc byte[16384];
        long size = 0;
        int count;
        while ((count = source.Read(buffer)) > 0)
        {
            token.ThrowIfCancellationRequested();
            if ((size += count) > f.Size) throw new InvalidDataException("解压大小异常");
            hash.AppendData(buffer[..count]);
            destination.Write(buffer[..count]);
        }
        if (size != f.Size || Convert.ToHexString(hash.GetHashAndReset()) != f.Hash)
            throw new InvalidDataException("增量文件校验失败");
    }

    private static async Task FetchRangeAsync(HttpClient client, DesktopRelease full, long start,
        byte[] buffer, CancellationToken token)
    {
        long end = start + buffer.Length - 1;
        for (int attempt = 0; ; attempt++)
        {
            try
            {
                using var timeout = CancellationTokenSource.CreateLinkedTokenSource(token);
                timeout.CancelAfter(TimeSpan.FromSeconds(90));
                using var request = new HttpRequestMessage(HttpMethod.Get, full.DownloadUrl);
                request.Headers.Range = new RangeHeaderValue(start, end);
                using var response = await client.SendAsync(request, HttpCompletionOption.ResponseHeadersRead, timeout.Token);
                var range = response.Content.Headers.ContentRange;
                if (response.StatusCode != HttpStatusCode.PartialContent || range?.From != start ||
                    range.To != end || range.Length != full.Size)
                    throw new InvalidDataException("服务器不支持指定文件范围");
                using var stream = await response.Content.ReadAsStreamAsync(timeout.Token);
                await stream.ReadExactlyAsync(buffer, timeout.Token);
                return;
            }
            catch (Exception e) when (!token.IsCancellationRequested && attempt < 2 &&
                e is IOException or HttpRequestException or OperationCanceledException)
            {
                await Task.Delay(500 << attempt, token);
            }
        }
    }
}
