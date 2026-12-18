using System.Text.Json;

namespace StrongholdAssistant.Desktop;

public sealed record SavedMapTemplateUnit(string OperatorId, int RowOffset, int ColOffset,
    string Direction, bool Elite, string[]? Equipment = null, int? SalePrice = null, Guid CopyId = default);
public sealed record SavedMapTemplate(Guid Id, string Name, DateTimeOffset SavedAt,
    SavedMapTemplateUnit[] Units, SavedMapTemplateUnit[]? Bench = null);

internal static class SavedMapTemplateStore
{
    private static readonly JsonSerializerOptions JsonOptions =
        new(JsonSerializerDefaults.Web) { WriteIndented = true };
    private static string DirectoryPath => Path.Combine(GameBridge.ConfigDirectory, "saved-map-templates");

    public static IReadOnlyList<SavedMapTemplate> Load()
    {
        if (!Directory.Exists(DirectoryPath))
            return [];
        return Directory.EnumerateFiles(DirectoryPath, "*.json")
            .Select(path => JsonSerializer.Deserialize<SavedMapTemplate>(File.ReadAllText(path), JsonOptions))
            .OfType<SavedMapTemplate>()
            .Where(item => !string.IsNullOrWhiteSpace(item.Name) && item.Units is { Length: > 0 })
            .OrderByDescending(item => item.SavedAt).ToArray();
    }

    public static void Save(SavedMapTemplate template)
    {
        Directory.CreateDirectory(DirectoryPath);
        var path = Path.Combine(DirectoryPath, $"{template.Id:N}.json");
        var temp = path + ".tmp";
        try
        {
            File.WriteAllText(temp, JsonSerializer.Serialize(template, JsonOptions));
            File.Move(temp, path);
        }
        finally
        {
            File.Delete(temp);
        }
    }
}
