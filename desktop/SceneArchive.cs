using System.Text.Json;
using System.Text.Encodings.Web;
using System.Text.Unicode;

namespace StrongholdAssistant.Desktop;

internal sealed class SceneArchive
{
    private static readonly JsonSerializerOptions Options = new(JsonSerializerDefaults.Web)
    {
        WriteIndented = true,
        Encoder = JavaScriptEncoder.Create(UnicodeRanges.BasicLatin, UnicodeRanges.CjkUnifiedIdeographs,
                                           UnicodeRanges.CjkSymbolsandPunctuation, UnicodeRanges.HalfwidthandFullwidthForms)
    };

    private readonly DateTimeOffset _created = DateTimeOffset.Now;
    private readonly string _device;
    internal DiagnosticSource Source { get; set; } = new("unknown", "unknown", "unknown");
    public string Folder { get; }
    public string ImagePath => Path.Combine(Folder, "screenshot.png");
    public string ShopPath => Path.Combine(Folder, "shop.png");
    public bool Paired { get; set; }
    public string? CaptureNote { get; set; }

    public SceneArchive(string root, string device)
    {
        _device = device;
        Folder = Path.Combine(root, _created.ToString("yyyy-MM-dd"),
            $"{_created:HH-mm-ss-fff}-{Guid.NewGuid():N}");
        Directory.CreateDirectory(Folder);
    }

    private string _file = "result.json";

    public void BeginRetry() => _file = $"retry-{DateTime.Now:HH-mm-ss-fff}-{Guid.NewGuid():N}.json";

    public void Record(string status, object? result = null, string? error = null)
    {
        var file = Path.Combine(Folder, _file);
        var data = new { created = _created, device = _device, source = Source, status,
            version = typeof(SceneArchive).Assembly.GetName().Version?.ToString(),
            image = File.Exists(ImagePath) ? "screenshot.png" : null,
            shopImage = File.Exists(ShopPath) ? "shop.png" : null, paired = Paired,
            captureNote = CaptureNote, result, error };
        File.WriteAllText(file + ".tmp", JsonSerializer.Serialize(data, Options));
        File.Move(file + ".tmp", file, true);
    }
}
