using System.Text.Json;

namespace StrongholdAssistant.Desktop;

public sealed record SavedLineupSlot(string OperatorId, int Index, bool Bench, bool Elite, string[] Equipment,
    Guid CopyId = default, string Direction = "right", int? SalePrice = null, int? OffsetRow = null, int? OffsetCol = null);
public sealed record SavedPosition(Guid CopyId, int Row, int Col, string Direction);
public sealed record SavedLineup(Guid Id, string Name, DateTimeOffset SavedAt, SavedLineupSlot[] Slots,
    [property: System.Text.Json.Serialization.JsonIgnore(Condition = System.Text.Json.Serialization.JsonIgnoreCondition.WhenWritingNull)]
    Dictionary<string, SavedPosition[]>? Maps = null)
{
    [System.Text.Json.Serialization.JsonIgnore]
    public string Label => $"{Name} · {ShortId}";
    [System.Text.Json.Serialization.JsonIgnore]
    public string ShortId => Id.ToString("N")[..6];
}

internal static class SavedLineupStore
{
    private static readonly JsonSerializerOptions JsonOptions = new(JsonSerializerDefaults.Web) { WriteIndented = true };
    private static string DirectoryPath => Path.Combine(GameBridge.ConfigDirectory, "saved-lineups");
    private static string LegacyDirectory => Path.Combine(
        Environment.GetEnvironmentVariable("LOCALAPPDATA") ??
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
        "WeishuSimulator", "saved-lineups");

    public static IReadOnlyList<SavedLineup> Load()
    {
        MigrateLegacyLineups();
        foreach (var old in SavedMapTemplateStore.Load())
        {
            var path = FilePath(old.Id);
            if (File.Exists(path) || File.Exists(path + ".deleted")) continue;
            var slots = old.Units.Concat(old.Bench ?? []).Select((u,i) =>
                new SavedLineupSlot(u.OperatorId, u.RowOffset < 0 ? u.ColOffset : i, u.RowOffset < 0,
                    u.Elite, u.Equipment ?? [], Guid.NewGuid(), u.Direction, u.SalePrice)).ToArray();
            var positions = old.Units.Zip(slots, (u,s) =>
                new SavedPosition(s.CopyId, u.RowOffset, u.ColOffset, u.Direction)).ToArray();
            Save(new(old.Id, old.Name, old.SavedAt, slots, new() { ["legacy"] = positions }));
        }
        if (!Directory.Exists(DirectoryPath)) return [];

        return Directory.EnumerateFiles(DirectoryPath, "*.json")
            .Select(path => JsonSerializer.Deserialize<SavedLineup>(File.ReadAllText(path), JsonOptions))
            .OfType<SavedLineup>().Where(lineup => !string.IsNullOrWhiteSpace(lineup.Name) && lineup.Slots is { Length: > 0 })
            .Select(Portable)
            .OrderByDescending(lineup => lineup.SavedAt).ToArray();
    }

    // 旧文件按地图分组。取最近一次保存的相对阵形，后续只维护一份干员状态。
    private static SavedLineup Portable(SavedLineup lineup)
    {
        var layout = lineup.Maps?.Values.LastOrDefault() ?? [];
        var slots = lineup.Slots.Select(s =>
        {
            var pos = layout.FirstOrDefault(p => p.CopyId == s.CopyId && p.Row >= 0);
            return s with
            {
                CopyId = s.CopyId == Guid.Empty ? Guid.NewGuid() : s.CopyId,
                OffsetRow = s.OffsetRow ?? pos?.Row, OffsetCol = s.OffsetCol ?? pos?.Col
            };
        }).ToArray();
        return lineup with { Slots = slots, Maps = null };
    }

    private static void MigrateLegacyLineups()
    {
        if (!Directory.Exists(LegacyDirectory))
            return;

        foreach (var file in Directory.EnumerateFiles(LegacyDirectory, "*.json"))
        {
            var target = Path.Combine(DirectoryPath, Path.GetFileName(file));
            if (File.Exists(target) || File.Exists(target + ".deleted"))
                continue;
            Directory.CreateDirectory(DirectoryPath);
            var temp = Path.Combine(DirectoryPath, $".{Guid.NewGuid():N}.tmp");
            try
            {
                File.Copy(file, temp);
                File.Move(temp, target);
            }
            catch (IOException) when (File.Exists(target)) { }
            finally
            {
                File.Delete(temp);
            }
        }
    }

    private static string FilePath(Guid id) => Path.Combine(DirectoryPath, $"{id:N}.json");

    // 保留删除标记，防止下次启动时从旧版目录再次导入。
    public static void Delete(Guid id) => File.Move(FilePath(id), FilePath(id) + ".deleted", true);

    public static void Save(SavedLineup lineup)
    {
        Directory.CreateDirectory(DirectoryPath);
        var path = FilePath(lineup.Id);
        var temp = path + $".{Guid.NewGuid():N}.tmp";
        try
        {
            File.WriteAllText(temp, JsonSerializer.Serialize(lineup, JsonOptions));
            File.Move(temp, path, true);
        }
        finally
        {
            File.Delete(temp);
        }
    }
}
