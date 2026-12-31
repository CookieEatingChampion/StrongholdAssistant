using System.ComponentModel;
using System.Diagnostics;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Interactivity;
using Avalonia.Media;
using Avalonia.Media.Imaging;
using Avalonia.Platform;
using SukiUI.Controls;

namespace StrongholdAssistant.Desktop;

public sealed partial class SettingsView : UserControl, INotifyPropertyChanged
{
    private NamedChoice _selected;
    private NamedChoice _selectedFont;
    private NamedChoice _selectedHighlightScope;
    private bool _trayEnabled = true;
    private bool _busy;
    private bool _checkingUpdate;
    private DesktopRelease? _availableUpdate;
    private string _updateStatus = "";
    public bool Configured { get; private set; }
    private string _status = "";
    private SimulatorViewModel? _simulator;
    private OperatorCard[] _operators = [];

    public SettingsView()
    {
        _selected = Devices[0];
        _pcMethod = PcMethods[0];
        _selectedFont = Fonts[0];
        _selectedHighlightScope = HighlightScopes[2];
        InitializeComponent();
        LoadCoach();
        DataContext = this;
    }

    public new event PropertyChangedEventHandler? PropertyChanged;
    public IReadOnlyList<NamedChoice> Devices { get; } =
        [new("mumu", "MuMu ADB"), new("ldplayer", "雷电 ADB"), new("pc", "明日方舟 PC")];
    public IReadOnlyList<NamedChoice> PcMethods { get; } =
    [
        new("FramePool", "WGC · 后台（推荐）"), new("PrintWindow", "PrintWindow · 后台"),
        new("DXGI_DesktopDup_Window", "DXGI · 前台"), new("ScreenDC", "ScreenDC · 前台")
    ];
    private NamedChoice _pcMethod;
    public bool IsPc => Selected.Id == "pc";
    public NamedChoice PcMethod
    {
        get => _pcMethod;
        set
        {
            if (value == null || value == _pcMethod) return;
            _pcMethod = value;
            Changed(nameof(PcMethod));
            if (CaptureService != null) CaptureService.PcMethod = value.Id;
            Status = "";
            if (IsPc) HighlightSettingsChanged?.Invoke();
        }
    }

    public IReadOnlyList<NamedChoice> Fonts { get; } =
    [
        new("Microsoft YaHei UI", "微软雅黑 UI"), new("Microsoft YaHei", "微软雅黑"),
        new("SimSun", "宋体"), new("SimHei", "黑体"), new("DengXian", "等线")
    ];

    public IReadOnlyList<NamedChoice> HighlightScopes { get; } =
    [
        new("lineup", "仅高亮阵容中干员"), new("preferred", "仅高亮偏好干员"),
        new("both", "高亮阵容和偏好干员")
    ];

    public NamedChoice SelectedHighlightScope
    {
        get => _selectedHighlightScope;
        set
        {
            if (value == null || value == _selectedHighlightScope)
                return;
            _selectedHighlightScope = value;
            Changed(nameof(SelectedHighlightScope));
            HighlightSettingsChanged?.Invoke();
        }
    }

    public string[] HighlightModes { get; } = ["常规 · 自适应", "快速 · 0.1 秒"];
    private int highlightMode;
    public int HighlightMode
    {
        get => highlightMode;
        set
        {
            if (value is not (0 or 1) || value == highlightMode) return;
            highlightMode = value;
            Changed(nameof(HighlightMode));
            HighlightSettingsChanged?.Invoke();
        }
    }

    private bool previewShop;
    public bool PreviewShop
    {
        get => previewShop;
        set
        {
            if (value == previewShop) return;
            previewShop = value;
            Changed(nameof(PreviewShop));
            HighlightSettingsChanged?.Invoke();
        }
    }

    private void PresetSlots(object? sender, RoutedEventArgs e)
    {
        ShopScale = sender == CompactSlots ? 90 : 100;
        ShopOffsetX = ShopOffsetY = 0;
    }

    private int shopScale = 100, shopOffsetX, shopOffsetY;
    public int ShopScale { get => shopScale; set => SetGeometry(ref shopScale, Math.Clamp(value, 70, 120), nameof(ShopScale)); }
    public int ShopOffsetX { get => shopOffsetX; set => SetGeometry(ref shopOffsetX, Math.Clamp(value, -200, 200), nameof(ShopOffsetX)); }
    public int ShopOffsetY { get => shopOffsetY; set => SetGeometry(ref shopOffsetY, Math.Clamp(value, -200, 200), nameof(ShopOffsetY)); }
    private void SetGeometry(ref int field, int value, string property)
    {
        if (field == value) return;
        field = value;
        Changed(property);
        HighlightSettingsChanged?.Invoke();
    }

    public int[] FontSizes { get; } = [13, 14, 15, 16, 17, 18];
    private int _selectedSize = 15;
    public int SelectedSize
    {
        get => _selectedSize;
        set
        {
            if (!FontSizes.Contains(value)) return;
            _selectedSize = value;
            if (Application.Current is { } app)
                for (int size = 9; size <= 20; size++)
                    app.Resources[$"AssistantFont{size}"] = (double)(size + value - 13);
            Changed(nameof(SelectedSize));
        }
    }

    public NamedChoice SelectedFont
    {
        get => _selectedFont;
        set
        {
            if (value == null || value == _selectedFont)
                return;
            _selectedFont = value;
            if (Application.Current is { } application)
                application.Resources["DefaultFontFamily"] =
                    new FontFamily($"{value.Id}, Microsoft YaHei UI, Microsoft YaHei, Segoe UI");
            Changed(nameof(SelectedFont));
        }
    }

    public NamedChoice Selected
    {
        get => _selected;
        set
        {
            if (value != null && _selected != value)
            {
                _selected = value;
                Changed(nameof(Selected));
                Changed(nameof(IsPc));
                Status = "";
                HighlightSettingsChanged?.Invoke();
            }
        }
    }
    public bool TrayEnabled
    {
        get => _trayEnabled;
        set { _trayEnabled = value; Changed(nameof(TrayEnabled)); }
    }
    public string Status
    {
        get => _status;
        private set
        {
            if (_status == value)
                return;
            _status = value;
            Changed(nameof(Status));
        }
    }
    public bool Busy
    {
        get => _busy;
        private set { _busy = value; Changed(nameof(Busy)); }
    }
    public string VersionLabel => $"当前版本 v{DesktopUpdate.CurrentVersion.ToString(3)}";
    public bool CheckingUpdate
    {
        get => _checkingUpdate;
        private set { _checkingUpdate = value; Changed(nameof(CheckingUpdate)); }
    }
    public bool CanOpenUpdate => _availableUpdate is not null;
    public string UpdateStatus
    {
        get => _updateStatus;
        private set { _updateStatus = value; Changed(nameof(UpdateStatus)); }
    }

    public event Action? HighlightSettingsChanged;

    public event Action? PreferencesChanged;
    public string PreferenceSummary => _operators.Length == 0
        ? "正在加载干员目录" : $"本赛季已选 {_operators.Count(op => op.Preferred)} 名";

    internal void AttachCatalog(GameCatalog catalog, SimulatorViewModel simulator)
    {
        _simulator = simulator;
        _operators = catalog.Operators.Select(data => simulator.FindOperator(data.Id))
            .OfType<OperatorCard>().ToArray();
        Changed(nameof(PreferenceSummary));
    }

    private async void ShowSheep(object? sender, RoutedEventArgs e)
    {
        if (TopLevel.GetTopLevel(this) is not Window owner)
            return;
        try
        {
            using var icon = new Bitmap(AssetLoader.Open(
                new Uri("avares://StrongholdAssistant.Desktop/Assets/FullAppIcon.png")));
            var preview = new SukiWindow
            {
                Title = "看看小羊", Width = 640, Height = 680,
                MinWidth = 320, MinHeight = 360,
                WindowStartupLocation = WindowStartupLocation.CenterOwner,
                Content = new Image
                {
                    Source = icon, Stretch = Stretch.Uniform,
                    Margin = new Thickness(12)
                }
            };
            await preview.ShowDialog(owner);
        }
        catch (Exception error) { Status = $"打开小羊图标失败：{error.Message}"; }
    }

    private async void ManagePreferences(object? sender, RoutedEventArgs e)
    {
        if (Busy || _simulator == null || TopLevel.GetTopLevel(this) is not Window owner)
            return;
        Busy = true;
        try
        {
            var dialog = new PreferenceDialog(_operators, async ids =>
            {
                var saved = await GameBridge.SetPreferencesAsync(ids);
                _simulator.ApplyPreferences(saved);
                Changed(nameof(PreferenceSummary));
                PreferencesChanged?.Invoke();
                Status = "偏好干员已保存";
            });
            await dialog.ShowDialog<bool>(owner);
        }
        catch (Exception error) { Status = $"偏好管理失败：{error.Message}"; }
        finally { Busy = false; }
    }


    public async Task LoadSettingsAsync()
    {
        try
        {
            var data = await GameBridge.RunAsync<CaptureSettings>(new { action = "settings" });
            PcMethod = PcMethods.FirstOrDefault(item => item.Id == data.PcMethod) ?? PcMethods[0];
            Selected = Devices.FirstOrDefault(item => item.Id == data.Device) ?? Devices[0];
            Configured = data.Configured;
            TrayEnabled = data.Tray;
            ShopScale = data.ShopScale;
            ShopOffsetX = data.ShopOffsetX;
            ShopOffsetY = data.ShopOffsetY;
            HighlightMode = data.FastHighlight ? 1 : 0;
            SelectedSize = data.FontSize;
            SelectedFont = Fonts.FirstOrDefault(item => item.Id == data.Font) ?? Fonts[0];
            SelectedHighlightScope = HighlightScopes.FirstOrDefault(item => item.Id == data.HighlightScope) ?? HighlightScopes[2];
        }
        catch (Exception error) { Status = error.Message; }
    }

    private void Changed(string property) => PropertyChanged?.Invoke(this, new PropertyChangedEventArgs(property));

    internal void ShowStartupIssue(string message) => Status = message;

    internal Task<Recognition> RecognizeAsync(string file) =>
        (CaptureService ?? throw new InvalidOperationException("识别服务尚未就绪")).RecognizeAsync(file);


    private async void SaveSettings(object? sender, RoutedEventArgs e)
    {
        Busy = true;
        try
        {
            await GameBridge.RunAsync<CaptureSettings>(new
            {
                action = "settings", device = Selected.Id, tray = TrayEnabled, font = SelectedFont.Id,
                shopScale = ShopScale, shopOffsetX = ShopOffsetX, shopOffsetY = ShopOffsetY,
                highlightScope = SelectedHighlightScope.Id, fastHighlight = HighlightMode == 1, fontSize = SelectedSize, pcMethod = PcMethod.Id
            });
            Configured = true;
            HighlightSettingsChanged?.Invoke();
            Status = "设置已保存";
        }
        catch (Exception error) { Status = error.Message; }
        finally { Busy = false; }
    }

    private async void TestCapture(object? sender, RoutedEventArgs e)
    {
        if (Busy)
            return;
        var path = TempScreenshot();
        Busy = true;
        try
        {
            await CaptureAsync(path);
            using var image = new Bitmap(path);
            if (TopLevel.GetTopLevel(this) is Window owner)
            {
                var preview = new SukiWindow
                {
                    Title = "截图测试", Width = 620, Height = 374,
                    WindowStartupLocation = WindowStartupLocation.CenterOwner,
                    Content = new Image { Source = image, Stretch = Stretch.Uniform, Margin = new Thickness(8) }
                };
                await preview.ShowDialog(owner);
            }
        }
        catch (Exception error)
        {
            Status = $"截图失败 · {error.Message}";
        }
        finally
        {
            Busy = false;
            if (File.Exists(path)) File.Delete(path);
        }
    }

    internal CaptureWorker? CaptureService { get; set; }

    internal async Task<CaptureSize> CaptureAsync(string output, string? sceneShopOutput = null)
    {
        var device = Selected;
        var mode = IsPc ? PcMethod.Name : device.Name;
        Status = IsPc && PcMethod.Id is "ScreenDC" or "DXGI_DesktopDup_Window"
            ? "前台截图 · 请在 6 秒内切回游戏" : $"正在截图 · {mode}";
        try
        {
            var service = CaptureService ?? throw new InvalidOperationException("截图服务尚未就绪");
            var result = sceneShopOutput == null ? await service.CaptureAsync(device.Id, output)
                : await service.CaptureSceneAsync(device.Id, output, sceneShopOutput);
            Status = $"截图成功 · {mode} · {result.Width} × {result.Height}";
            return result;
        }
        catch (Exception error)
        {
            Status = $"截图失败 · {error.Message}";
            throw;
        }
    }

    internal static string TempScreenshot() =>
        Path.Combine(Path.GetTempPath(), $"Stronghold-{Guid.NewGuid():N}.png");

    private void Restart(object? sender, RoutedEventArgs e)
    {
        if (InstallOnExit && Ready) { InstallUpdate(sender, e); return; }
        try
        {
            var executable = Environment.ProcessPath ?? throw new InvalidOperationException("找不到启动路径");
            var info = new ProcessStartInfo(executable) { WorkingDirectory = AppContext.BaseDirectory };
            if (Path.GetFileNameWithoutExtension(executable).Equals("dotnet", StringComparison.OrdinalIgnoreCase))
                info.ArgumentList.Add(typeof(App).Assembly.Location);
            if (Process.Start(info) == null)
                throw new InvalidOperationException("启动失败");
            (TopLevel.GetTopLevel(this) as Window)?.Close();
        }
        catch (Exception error) { Status = $"重启失败 · {error.Message}"; }
    }

    private void OpenUpdate(object? sender, RoutedEventArgs e)
    {
        if (_availableUpdate is not { } release) return;
        try
        {
            Process.Start(new ProcessStartInfo(release.DownloadUrl.AbsoluteUri) { UseShellExecute = true });
        }
        catch (Exception error) { UpdateStatus = $"打开下载地址失败：{error.Message}"; }
    }
}
