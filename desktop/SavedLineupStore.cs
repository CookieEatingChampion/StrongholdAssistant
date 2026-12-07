using System.Text.Json;

namespace StrongholdAssistant.Desktop;

public sealed record SavedLineupSlot(string OperatorId, int Index, bool Bench, bool Elite, string[] Equipment);
public sealed record SavedLineup(Guid Id, string Name, DateTimeOffset SavedAt, SavedLineupSlot[] Slots);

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
        if (!Directory.Exists(DirectoryPath))
            return [];

        return Directory.EnumerateFiles(DirectoryPath, "*.json")
            .Select(path => JsonSerializer.Deserialize<SavedLineup>(File.ReadAllText(path), JsonOptions))
            .OfType<SavedLineup>().Where(lineup => !string.IsNullOrWhiteSpace(lineup.Name) && lineup.Slots is { Length: > 0 })
            .OrderByDescending(lineup => lineup.SavedAt).ToArray();
    }

    private static void MigrateLegacyLineups()
    {
        if (!Directory.Exists(LegacyDirectory))
            return;

        foreach (var file in Directory.EnumerateFiles(LegacyDirectory, "*.json"))
        {
            var target = Path.Combine(DirectoryPath, Path.GetFileName(file));
            if (File.Exists(target))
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

    public static void Save(SavedLineup lineup)
    {
        Directory.CreateDirectory(DirectoryPath);
        var path = Path.Combine(DirectoryPath, $"{lineup.Id:N}.json");
        var temp = path + ".tmp";
        try
        {
            File.WriteAllText(temp, JsonSerializer.Serialize(lineup, JsonOptions));
            File.Move(temp, path);
        }
        finally
        {
            File.Delete(temp);
        }
    }
}
