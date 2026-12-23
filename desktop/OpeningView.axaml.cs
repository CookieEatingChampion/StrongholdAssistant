using System.ComponentModel;
using Avalonia.Controls;
using Avalonia.Input;
using Avalonia.Interactivity;
using Avalonia.Media.Imaging;
using Avalonia.Platform.Storage;

namespace StrongholdAssistant.Desktop;

public sealed partial class OpeningView : UserControl, INotifyPropertyChanged, IDisposable
{
    private SimulatorViewModel? _simulator;
    private SettingsView? _settings;
    private string? _image;
    private string? _temporary;
    private Bitmap? _preview;
    private bool _busy;
    private bool _showOperatorBonds;
    private string _status = "导入、拖入或快捷截取开局画面";
    private string _ocrLines = "";
    private string _recommendationsStatus = "完成开局分析后显示 5 组代表阵容";
    private RecommendationCard[] _recommendations = [];

    public OpeningView()
    {
        InitializeComponent();
        DataContext = this;
    }

    public new event PropertyChangedEventHandler? PropertyChanged;
    internal Func<RecommendationCard[], RecommendationCard[]>? PrepareRecommendations;
    internal event Action? OpeningApplied;

    private int revision;
    private LiveBans? confirmed;
    private string[]? Excluded => confirmed?.Exclusions is { } groups &&
        SelectedBonds.ToHashSet().SetEquals(confirmed.Names)
        ? groups.Values.SelectMany(names => names).Distinct().Order().ToArray() : null;

    internal void ShowCandidates(LiveBans[] choices)
    {
        BanDetails.IsVisible = choices.Length != 0;
        BanDetails.Text = string.Join("\n", choices.Select((choice,i) =>
            $"候选 {i+1} · {string.Join("、",choice.Names)} · 禁用 {choice.Exclusions!.Values.SelectMany(x => x).Distinct().Count()} 人"));
        ToolTip.SetTip(BanDetails, string.Join("\n", choices.SelectMany((choice,i) =>
            choice.Exclusions!.Select(g => $"{i+1} · {g.Key}  {string.Join("、",g.Value)}"))));
    }

    internal async Task ApplyLive(LiveBans data, Func<bool> active)
    {
        confirmed = data;
        Check(MainChoices,data.Names);
        Check(SubChoices,data.Names);
        BanDetails.Text = data.Exclusions == null ? "已同步禁用盟约 · 按本地规则推算干员" : "已同步禁用盟约与干员 · 悬停查看明细";
        BanDetails.IsVisible = true;
        ToolTip.SetTip(BanDetails, data.Exclusions == null ? null :
            string.Join("\n",data.Exclusions.Select(g => $"{g.Key}  {string.Join("、",g.Value)}")));
        await Apply(active);
    }

    internal void ResetSession()
    {
        revision++;
        confirmed = null;
        BanDetails.IsVisible = false;
        _preview?.Dispose();
        _preview = null;
        _image = null;
        OcrLines = "";
        Status = "等待下一局开局画面";
        Changed(nameof(Preview), nameof(CanRecognize));
        Check(MainChoices, []);
        Check(SubChoices, []);
        Check(Training, []);
        SelectedMap = Maps.FirstOrDefault();
        SelectedBoss = Bosses.FirstOrDefault();
        Recommendations = [];
        RecommendationsStatus = "等待开局";
        Available = [];
        PreferredBans = [];
        Changed(nameof(Available), nameof(PreferredBans));
        _simulator?.ApplyOpening(new HashSet<string>(), null, preserveDraft: true);
    }

    internal void ShowNetworkStatus(string message)
    {
        if (!Busy && _image == null && confirmed == null && Status != message) Status = message;
    }

    internal bool OpeningBlocked { get; private set; }
    private bool panelOnly;
    internal bool ManualClose { get; private set; }
    internal void ResetProbe()
    {
        OpeningBlocked = false;
        panelOnly = false;
        ManualClose = false;
    }

    internal async Task<bool> ProbeAsync(Func<bool> active)
    {
        if (_settings?.CaptureService is not { } worker || Busy || !active()) return false;
        bool captured = false;
        var device = _settings.Selected.Id;
        await Run(async () =>
        {
            var path = SettingsView.TempScreenshot();
            try
            {
                var shot = await worker.CaptureOpeningAsync(device, path, panelOnly && device == "pc");
                if (!active() || _settings.Selected.Id != device) return;
                ManualClose = shot.ManualClose;
                panelOnly = shot.PanelOnly;
                OpeningBlocked = shot.OpeningBlocked;
                var note = shot.CaptureNote ?? "等待准备阶段";
                if (Status != note) Status = note;
                if (shot.Width == 0) return;
                captured = true;
                var result = await _settings.RecognizeAsync(path);
                if (!active() || _settings.Selected.Id != device) return;
                await Recognize(path, true, result, active);
                if (shot.ManualClose && active()) Status += " · 请手动关闭盟约面板";
            }
            finally { if (_temporary != path && File.Exists(path)) File.Delete(path); }
        });
        return captured;
    }
    public IReadOnlyList<OpeningChoice> MainChoices { get; private set; } = [];
    public IReadOnlyList<OpeningChoice> SubChoices { get; private set; } = [];
    public IReadOnlyList<OpeningChoice> Training { get; private set; } = [];
    public IReadOnlyList<NamedChoice> Maps { get; private set; } = [];
    public IReadOnlyList<NamedChoice> Bosses { get; private set; } = [];
    public IReadOnlyList<AvailableGroup> Available { get; private set; } = [];
    public IReadOnlyList<OperatorCard> PreferredBans { get; private set; } = [];
    public RecommendationCard[] Recommendations
    {
        get => _recommendations;
        private set { _recommendations = value; Changed(nameof(Recommendations), nameof(HasRecommendations)); }
    }
    public bool HasRecommendations => Recommendations.Length > 0;
    public string RecommendationsStatus
    {
        get => _recommendationsStatus;
        private set { _recommendationsStatus = value; Changed(nameof(RecommendationsStatus)); }
    }
    public IReadOnlyList<OpeningRecord> History { get; private set; } = [];
    public OpeningRecord? SelectedRecord { get; set; }

    private NamedChoice? _selectedMap;
    public NamedChoice? SelectedMap
    {
        get => _selectedMap;
        set { _selectedMap = value; Changed(nameof(SelectedMap)); }
    }
    private NamedChoice? _selectedBoss;
    public NamedChoice? SelectedBoss
    {
        get => _selectedBoss;
        set { _selectedBoss = value; Changed(nameof(SelectedBoss)); }
    }

    public string Status
    {
        get => _status;
        private set { _status = value; Changed(nameof(Status)); }
    }
    public string OcrLines
    {
        get => _ocrLines;
        private set { _ocrLines = value; Changed(nameof(OcrLines)); }
    }
    public Bitmap? Preview => _preview;
    public bool Busy
    {
        get => _busy;
        private set { _busy = value; Changed(nameof(Busy), nameof(CanRecognize)); }
    }
    public bool CanRecognize => !Busy && _image != null;
    public bool ShowOperatorBonds
    {
        get => _showOperatorBonds;
        set
        {
            if (_showOperatorBonds == value)
                return;
            _showOperatorBonds = value;
            foreach (var item in Available.SelectMany(group => group.Operators))
                item.ShowBonds = value;
            Changed(nameof(ShowOperatorBonds));
        }
    }

    internal async Task InitializeCatalogAsync(GameCatalog catalog, SimulatorViewModel simulator, SettingsView settings)
    {
        _simulator = simulator;
        _settings = settings;
        MainChoices = catalog.Bonds.Where(b => b.Bannable && b.Kind == "主盟约")
            .Select(b => new OpeningChoice(b.Name, b.Kind)).ToArray();
        SubChoices = catalog.Bonds.Where(b => b.Bannable && b.Kind == "副盟约")
            .Select(b => new OpeningChoice(b.Name, b.Kind)).ToArray();
        Training = catalog.Training.Select(group => new OpeningChoice(group.Name)).ToArray();
        Maps = [new("", "地图待确认"), ..catalog.Maps.Select(map => new NamedChoice(map.Id, map.Name))];
        Bosses = [new("", "Boss 待确认"), ..catalog.Bosses.DistinctBy(boss => boss.Name)
            .Select(boss => new NamedChoice(boss.Id, boss.Name))];
        Changed(nameof(MainChoices), nameof(SubChoices), nameof(Training), nameof(Maps), nameof(Bosses));
        SelectedMap = Maps[0];
        SelectedBoss = Bosses[0];
        try { await RefreshHistory(); }
        catch (Exception error) { Status = error.Message; }
    }

    private void Changed(params string[] properties)
    {
        foreach (var property in properties)
            PropertyChanged?.Invoke(this, new PropertyChangedEventArgs(property));
    }

    private async Task Run(Func<Task> body)
    {
        if (Busy || _simulator == null)
            return;
        Busy = true;
        try { await body(); }
        catch (Exception error) { Status = error.Message; }
        finally { Busy = false; }
    }

    private async void ChooseFile(object? sender, RoutedEventArgs e)
    {
        var provider = TopLevel.GetTopLevel(this)?.StorageProvider;
        if (provider == null)
            return;
        var choices = await provider.OpenFilePickerAsync(new FilePickerOpenOptions
        {
            AllowMultiple = false, Title = "选择开局截图",
            FileTypeFilter = [FilePickerFileTypes.ImageAll]
        });
        if (choices.FirstOrDefault()?.TryGetLocalPath() is { } path)
            await Run(() => Recognize(path));
    }

    private void ResizeScreenshotPreview(object? sender, SizeChangedEventArgs e)
    {
        if (sender is Border preview && e.WidthChanged && e.NewSize.Width > 0)
            preview.Height = Math.Min(190, Math.Round(e.NewSize.Width * 9 / 16));
    }

    private void DragOver(object? sender, DragEventArgs e) =>
        e.DragEffects = !Busy && e.DataTransfer.TryGetFiles()?.Length > 0 ? DragDropEffects.Copy : DragDropEffects.None;

    private async void DropImage(object? sender, DragEventArgs e)
    {
        if (e.DataTransfer.TryGetFiles()?.FirstOrDefault()?.TryGetLocalPath() is { } path)
            await Run(() => Recognize(path));
    }

    private async void Capture(object? sender, RoutedEventArgs e) => await Run(async () =>
    {
        if (_settings == null)
            return;
        Status = _settings.Selected.Id == "pc" ? "正在读取 PC 游戏窗口…" : "正在截图…";
        var path = SettingsView.TempScreenshot();
        try
        {
            await _settings.CaptureAsync(path);
            await Recognize(path, temporary: true);
        }
        finally
        {
            if (_temporary != path && File.Exists(path))
                File.Delete(path);
        }
    });

    private async void RetryRecognition(object? sender, RoutedEventArgs e)
    {
        if (_image is { } path)
            await Run(() => Recognize(path, _temporary == path));
    }

    private async Task Recognize(string path, bool temporary = false, Recognition? known = null, Func<bool>? active = null)
    {
        var version = revision;
        var image = new Bitmap(path);
        _preview?.Dispose();
        _preview = image;
        if (_temporary != null && _temporary != path)
            File.Delete(_temporary);
        _temporary = temporary ? path : null;
        _image = path;
        Changed(nameof(Preview), nameof(CanRecognize));

        string[] Current(IReadOnlyList<OpeningChoice> options) => options.Where(p => p.Checked).Select(p => p.Name).ToArray();
        var mainBefore = Current(MainChoices);
        var subBefore = Current(SubChoices);
        var trainingBefore = Current(Training);
        var mapBefore = SelectedMap;
        var bossBefore = SelectedBoss;
        Status = "正在识别禁用盟约、地图和 Boss…";
        var result = known ?? await (_settings ?? throw new InvalidOperationException("识别服务尚未就绪"))
            .RecognizeAsync(path);
        if (version != revision || active != null && !active()) return;
        OcrLines = string.Join('\n', result.Lines);
        if (SelectedBoss == bossBefore && Bosses.FirstOrDefault(b => b.Id == result.BossId) is { } boss)
            SelectedBoss = boss;
        if (result.Training.Length > 0 && Current(Training).SequenceEqual(trainingBefore))
            Check(Training, result.Training);
        if (!result.Ok)
        {
            Status = $"{result.Reason}，可手动修正后应用";
            return;
        }
        if (Current(MainChoices).SequenceEqual(mainBefore))
            Check(MainChoices, result.Main);
        if (Current(SubChoices).SequenceEqual(subBefore))
            Check(SubChoices, result.Sub);
        if (SelectedMap == mapBefore && !string.IsNullOrEmpty(result.Stage) && Maps.FirstOrDefault(map => map.Id == result.Stage) is { } detected)
            SelectedMap = detected;
        await Apply(active);
    }

    private static void Check(IEnumerable<OpeningChoice> options, string[] names)
    {
        foreach (var option in options)
            option.Checked = names.Contains(option.Name);
    }

    private string[] Selected(IEnumerable<OpeningChoice> choices) =>
        choices.Where(c => c.Checked).Select(c => c.Name).ToArray();

    internal string[] SelectedBonds => Selected(MainChoices).Concat(Selected(SubChoices)).ToArray();
    internal void RefreshPreferredBans()
    {
        if (_simulator?.Catalog is not { } catalog)
            return;
        PreferredBans = catalog.Operators.Select(data => _simulator.FindOperator(data.Id))
            .OfType<OperatorCard>().Where(op => op.Banned && op.Preferred).ToArray();
        Changed(nameof(PreferredBans));
    }

    internal RecommendationContext RecommendationContext => new(
        SelectedBonds,
        SelectedBoss is { Id.Length: > 0 } boss ? boss.Name : "",
        Selected(Training),
        SelectedMap is { Id.Length: > 0 } map ? map.Name : "", Excluded);

    private async Task Apply(Func<bool>? active = null)
    {
        var main = Selected(MainChoices);
        var sub = Selected(SubChoices);
        int version = ++revision;
        var excluded = Excluded;
        if (confirmed != null && !SelectedBonds.ToHashSet().SetEquals(confirmed.Names))
            BanDetails.IsVisible = false;
        var bans = await GameBridge.RunAsync<OpeningBans>(new { action = "analyze", main, sub, excluded });
        if (version != revision || active != null && !active()) return;
        var simulator = _simulator!;
        Available = bans.Groups.Select(g => new AvailableGroup(g.Name, g.Ids
            .Select(simulator.FindOperator).OfType<OperatorCard>()
            .Select(op => new AvailableOperator(op, ShowOperatorBonds)).ToArray())).ToArray();
        PreferredBans = bans.PreferredBanned.Select(simulator.FindOperator).OfType<OperatorCard>().ToArray();
        Changed(nameof(Available), nameof(PreferredBans));
        simulator.ApplyOpening(bans.Banned.ToHashSet(), SelectedMap?.Id, preserveDraft: active != null);
        Recommendations = [];
        OpeningApplied?.Invoke();
        Status = $"已同步 · 禁用 {bans.Banned.Length} 名干员 · {SelectedMap?.Name ?? "地图待确认"}";
        await RefreshRecommendations(main.Concat(sub).ToArray(), excluded, version);
    }

    private async void ApplySelection(object? sender, RoutedEventArgs e) => await Run(() => Apply());
    private async Task RefreshRecommendations(string[] banned, string[]? excluded, int version)
    {
        RecommendationsStatus = "正在筛选并聚类阵容…";
        try
        {
            var response = await GameBridge.RunAsync<RecommendationResponse>(
                new { action = "opening_recommendations", banned, excluded }, seconds: 45);
            if (version != revision) return;
            Recommendations = PrepareRecommendations?.Invoke(response.Items ?? []) ?? response.Items ?? [];
            RecommendationsStatus = $"已显示 {Recommendations.Length} 组代表阵容" +
                (string.IsNullOrWhiteSpace(response.OnlineError) ? "" : $" · {response.OnlineError}");
        }
        catch (Exception error)
        {
            if (version != revision) return;
            Recommendations = [];
            RecommendationsStatus = $"生成推荐失败：{error.Message}";
        }
    }

    private async void ClearBans(object? sender, RoutedEventArgs e) => await Run(async () =>
    {
        Check(MainChoices, []);
        Check(SubChoices, []);
        SelectedMap = Maps.FirstOrDefault();
        await Apply();
    });

    private async Task RefreshHistory()
    {
        History = await GameBridge.RunAsync<OpeningRecord[]>(new { action = "history" });
        Changed(nameof(History));
    }

    private async void RestoreHistory(object? sender, RoutedEventArgs e) => await Run(async () =>
    {
        if (SelectedRecord is not { } item)
            return;
        Check(MainChoices, item.Main ?? []);
        Check(SubChoices, item.Sub ?? []);
        Check(Training, item.Training ?? []);
        SelectedBoss = Bosses.FirstOrDefault(boss => boss.Id == item.BossId || boss.Name == item.Boss) ?? Bosses[0];
        SelectedMap = Maps.FirstOrDefault(map => map.Id == item.Stage) ?? Maps[0];
        await Apply();
    });

    private async void SaveHistory(object? sender, RoutedEventArgs e) => await Run(async () =>
    {
        await GameBridge.RunAsync<bool>(new
        {
            action = "record", file = _image, excluded = Excluded, main = Selected(MainChoices), sub = Selected(SubChoices),
            bossId = SelectedBoss?.Id, training = Selected(Training), stage = SelectedMap?.Id
        });
        await RefreshHistory();
        Status = "本局记录已保存";
    });

    public void Dispose()
    {
        _preview?.Dispose();
        if (_temporary != null && File.Exists(_temporary))
            File.Delete(_temporary);
    }
}
