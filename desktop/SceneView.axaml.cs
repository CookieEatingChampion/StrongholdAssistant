using Avalonia.Interactivity;
using Avalonia.Platform.Storage;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Input.Platform;
using Avalonia.Media;
using Avalonia.Media.Imaging;

namespace StrongholdAssistant.Desktop;

internal sealed record UnitCandidate(string Name, double Score);
internal sealed record SceneSpot(int Row, int Col, int X, int Y, int Size, int Tier, int BadgeX, int BadgeY,
    string Name, bool? Elite, UnitCandidate[] Candidates, string Kind = "operator");
internal sealed record SceneBond(string Name, bool? Active, int? Stacks, bool ActivationOnly = false);
internal sealed record SceneReview(string Summary, string Note, bool Ready, int Width, int Top,
    double Scale, bool Collapsed, SceneSpot[] Units, SceneBond[] Bonds,
    string? Advice = null, string[]? Economy = null, System.Text.Json.JsonElement? Shop = null);
internal sealed record ReviewedUnit(int Row, int Col, string Name, bool? Elite);

public sealed partial class SceneView : UserControl, IDisposable
{
    private static string Location(int row, int col) => row < 0 ? $"备战 {col+1}" : $"场上 {row+1} 行 {col+1} 列";

    private SettingsView? _settings;
    private SimulatorViewModel? _simulator;
    private Bitmap? _preview;
    private Window? _advisor;
    private string? _path;
    private SceneArchive? _archive;
    private bool _capturing;
    private DiagnosticSource? _source;
    private Func<DiagnosticSample>? _report;

    private void ReportScene(object? sender, RoutedEventArgs e)
    {
        if (_report != null) _settings?.Report(_report(), TopLevel.GetTopLevel(this) as Window);
    }
    private static string ArchiveRoot => Path.Combine(GameBridge.ConfigDirectory, "agnet-analysis");

    public SceneView() => InitializeComponent();

    internal void Attach(SimulatorViewModel simulator, SettingsView settings)
    {
        _simulator = simulator;
        _settings = settings;
        Actions.IsEnabled = true;
    }

    public void Dispose()
    {
        _advisor?.Close();
        Results.Content = null;
        _preview?.Dispose();
        _preview = null;
    }

    private void OpenArchive(object? sender, RoutedEventArgs e)
    {
        try
        {
            Directory.CreateDirectory(ArchiveRoot);
            System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo(ArchiveRoot)
                { UseShellExecute = true });
        }
        catch (Exception error) { Feedback.Text = error.Message; }
    }

    private async void CaptureScene(object? sender, RoutedEventArgs e) => await Run(null);

    private void OpenAdvisor(object? sender, RoutedEventArgs e)
    {
        if (_advisor != null) { _advisor.Activate(); return; }
        if (_settings is not { } settings) return;
        var ask = new Button { Content = "给个建议", HorizontalAlignment = Avalonia.Layout.HorizontalAlignment.Stretch };
        var answer = new TextBlock { TextWrapping = TextWrapping.Wrap, Text = "点击后读取当前画面" };
        var window = new Window { Title = "战术顾问 · 本地规则", Topmost = true, Width = 325,
            Height = 245, MinWidth = 240, MinHeight = 150, ShowActivated = false,
            Content = new StackPanel { Margin = new Thickness(12), Spacing = 10,
                Children = { ask, new ScrollViewer { MaxHeight = 135, Content = answer } } } };
        _advisor = window;
        var expiry = new Avalonia.Threading.DispatcherTimer { Interval = TimeSpan.FromSeconds(15) };
        expiry.Tick += (_, _) => { expiry.Stop(); answer.Text = "建议已过期，点击重新分析"; };
        window.Closed += (_, _) => { expiry.Stop(); _advisor = null; };
        ask.Click += async (_, _) =>
        {
            if (_capturing) { answer.Text = "正在截取场面，请稍后再试"; return; }
            _capturing = true;
            var path = SettingsView.TempScreenshot();
            var shop = SettingsView.TempScreenshot();
            expiry.Stop();
            ask.IsEnabled = false;
            answer.Text = "正在读取局面…";
            try
            {
                window.Hide();
                await Task.Delay(120);
                if (_advisor != window) return;
                var capture = await settings.CaptureAsync(path, shop);
                if (_advisor != window) return;
                window.Show();
                var stamp = DateTime.Now;
                var result = await GameBridge.RunAsync<SceneReview>(new { action = "sceneReview", file = path,
                    shopFile = capture.Paired ? shop : null }, 150);
                var age = (int)(DateTime.Now - stamp).TotalSeconds;
                if (_advisor != window) return;

                answer.Text = $"{stamp:HH:mm:ss} 快照 · 已过 {age} 秒，操作后请重算\n{capture.CaptureNote}\n{result.Advice}";
                expiry.Interval = TimeSpan.FromSeconds(15);
                expiry.Start();
            }
            catch (Exception ex) { answer.Text = ex.Message; }
            finally
            {
                if (_advisor == window && !window.IsVisible) window.Show();
                ask.IsEnabled = true;
                _capturing = false;
                foreach (var temp in new[] { path, shop })
                {
                    try { File.Delete(temp); }
                    catch (Exception ex) { answer.Text += $"\n临时截图清理失败 · {ex.Message}"; }
                }
            }
        };
        window.Show();
    }

    private async void RetryScene(object? sender, RoutedEventArgs e)
    {
        if (_path != null) await Run(_path, _archive);
    }

    private async void ImportScene(object? sender, RoutedEventArgs e)
    {
        var provider = TopLevel.GetTopLevel(this)?.StorageProvider;
        if (provider == null) return;
        try
        {
            var files = await provider.OpenFilePickerAsync(new FilePickerOpenOptions
            {
                Title = "导入完整游戏画面", AllowMultiple = false,
                FileTypeFilter = [FilePickerFileTypes.ImageAll]
            });
            if (files.FirstOrDefault()?.TryGetLocalPath() is { } path)
                await Run(path);
        }
        catch (Exception error) { Feedback.Text = error.Message; }
    }

    private async Task Run(string? path, SceneArchive? archive = null)
    {
        if (_settings == null || !Actions.IsEnabled || TopLevel.GetTopLevel(this) is not Window owner) return;
        if (_capturing) { Feedback.Text = "正在截取场面，请稍后再试"; return; }
        Actions.IsEnabled = false;
        Retry.IsEnabled = false;
        _report = null;
        _source = archive?.Source ?? (path == null ? _settings.RequestedSource() : new("import", "file", "file"));
        _path = null;
        _archive = null;
        var created = DateTimeOffset.Now;
        byte[]? snapshot = null;
        Results.Content = null;
        _preview?.Dispose();
        _preview = null;
        try
        {
            if (path == null)
            {
                var device = _settings.Selected;
                archive = new SceneArchive(ArchiveRoot, device.Id) { Source = _source };
                archive.Record("capturing");
                Feedback.Text = "正在记录商店并等待棋盘稳定，请勿操作游戏";
                _capturing = true;
                try
                {
                    var frame = await _settings.CaptureAsync(archive.ImagePath, archive.ShopPath);
                    archive.Paired = frame.Paired;
                    archive.CaptureNote = frame.CaptureNote;
                    _source = archive.Source = _source.WithFrame(frame);
                }
                finally { _capturing = false; }
                path = archive.ImagePath;
            }
            else archive?.BeginRetry();
            _path = path;
            _archive = archive;
            Retry.IsEnabled = true;
            archive?.Record("analyzing");
            Feedback.Text = (archive?.CaptureNote is { Length: > 0 } note ? note + " · " : "") + "正在本地识别场面和干员…";
            _preview = new Bitmap(path);
            _source = _source with { Width = _preview.PixelSize.Width, Height = _preview.PixelSize.Height };
            using var stream = new MemoryStream();
            _preview.Save(stream);
            snapshot = stream.ToArray();
            Results.Content = new Image { Source = _preview, Stretch = Stretch.Uniform };
            var result = await GameBridge.RunAsync<SceneReview>(new { action = "sceneReview", file = path,
                shopFile = archive is { Paired: true } ? archive.ShopPath : null }, 150);
            if (archive?.CaptureNote is { Length: > 0 } captureNote)
                result = result with { Note = captureNote + " · " + result.Note };
            archive?.Record("completed", result);
            archive = null;
            ShowResult(path, _preview, result, owner, new(_source, "场面识别", result, snapshot) { Created = created });
            Feedback.Text = _archive == null ? "识别完成 · 手动导入" : "识别完成 · 截图和结果已归档";
        }
        catch (Exception error)
        {
            Feedback.Text = error.Message;
            _report = () => new(_source, "场面识别", new { error = error.Message }, snapshot) { Created = created };
            try { archive?.Record("failed", error: error.Message); }
            catch (Exception io) { Feedback.Text += $" · 归档失败 {io.Message}"; }
        }
        finally { Actions.IsEnabled = true; ReportButton.IsEnabled = _report != null; }
    }

    private void ShowResult(string path, Bitmap preview, SceneReview result, Window owner, DiagnosticSample sample)
    {
        _report = () => sample;
        if (_simulator?.Catalog is not { } catalog) return;
        var panel = new StackPanel { Spacing = 10, Margin = new Thickness(18) };
        var header = new Grid { ColumnDefinitions = new ColumnDefinitions("*,*"), ColumnSpacing = 12 };
        var summary = new StackPanel { Spacing = 6 };
        summary.Children.Add(new TextBlock { Text = result.Summary.Split('\n')[0], FontWeight = FontWeight.Bold });
        if (result.Bonds.Length == 0)
            summary.Children.Add(new TextBlock { Text = "未识别到顶部盟约" });
        foreach (var bond in result.Bonds)
        {
            var state = bond.Active switch { true => "已激活", false => "未激活", null => "状态待确认" };
            var count = bond.ActivationOnly ? "" : bond.Stacks is int stacks ? $"{stacks} 层" : "层数待确认";
            var line = new Grid { ColumnDefinitions = new ColumnDefinitions("*,*,*"), ColumnSpacing = 6 };
            var name = new TextBlock { Text = bond.Name, FontWeight = FontWeight.SemiBold };
            var status = new TextBlock { Text = state };
            if (bond.Active == true) status.Foreground = Brushes.SeaGreen;
            if (bond.Active == false) status.Opacity = .7;
            var layers = new TextBlock { Text = count };
            Grid.SetColumn(status, 1);
            Grid.SetColumn(layers, 2);
            line.Children.Add(name);
            line.Children.Add(status);
            line.Children.Add(layers);
            summary.Children.Add(line);
        }
        Grid.SetColumn(summary, 1);
        header.Children.Add(new Image { Source = preview, Stretch = Stretch.Uniform, MaxHeight = 235 });
        header.Children.Add(summary);
        panel.Children.Add(header);
        if (result.Advice is { } advice)
        {
            panel.Children.Add(new TextBlock { Text = "战术建议 · 原始截图 · 本地规则", FontWeight = FontWeight.Bold });
            panel.Children.Add(new TextBlock { Text = advice, TextWrapping = TextWrapping.Wrap });
            panel.Children.Add(new TextBlock { Text = string.Join("\n", result.Economy ?? []),
                TextWrapping = TextWrapping.Wrap, Opacity = .8 });
        }
        var rows = new StackPanel { Spacing = 8 };
        var message = new TextBlock { TextWrapping = TextWrapping.Wrap, Text = result.Note };
        var controls = new WrapPanel();
        var copy = new Button { Content = "复制纯文本" };
        var learn = new Button { Content = "保存勾选样本", IsVisible = result.Ready };
        var import = new Button { Content = "导入无限制站位", IsVisible = result.Ready };
        var add = new Button { Content = "补录干员", IsVisible = result.Ready };
        var editors = new List<(Func<ReviewedUnit> Read, CheckBox Save, SceneSpot? Spot)>();
        var slots = Enumerable.Range(0,4).SelectMany(r => Enumerable.Range(1,7).Select(c => (row:r,col:c)))
            .Concat(Enumerable.Range(0,10).Select(c => (row:-1,col:c))).ToArray();
        var names = catalog.Operators.OrderBy(op => op.Tier).ThenBy(op => op.Name).Select(op => op.Name).ToArray();
        var states = new[] { "待确认", "普通", "精锐" };
        if (result.Ready)
        {
            panel.Children.Add(new TextBlock { Text = "场上与备战区",
                FontSize = 18, FontWeight = FontWeight.Bold });
            panel.Children.Add(new TextBlock { Text = "候选分数来自模型或模板，仅供核对。可更换位置、姓名和精锐状态，误检请选“忽略”。",
                TextWrapping = TextWrapping.Wrap });
            panel.Children.Add(rows);
        }

        void AddRow(SceneSpot? spot)
        {
            var pos = spot == null ? Array.FindIndex(slots, s => !editors.Any(e =>
                e.Read().Row == s.row && e.Read().Col == s.col && e.Read().Name != "忽略"))
                : Array.IndexOf(slots,(spot.Row,spot.Col));
            if (pos < 0) { message.Text = "没有可补录的空位"; return; }
            var location = new ComboBox { ItemsSource = slots.Select(s => Location(s.row,s.col)).ToArray(),
                SelectedIndex = pos, Width = 152 };
            var choices = new[] { "未识别干员", "忽略" }.Concat(spot?.Candidates.Select(c => c.Name) ?? [])
                .Concat(names).Distinct().ToArray();
            var identity = new ComboBox { ItemsSource = choices, Width = 144,
                SelectedIndex = spot?.Kind == "nonOperator" ? 1 : Math.Max(0, Array.IndexOf(choices,spot?.Name)) };
            var elite = new ComboBox { ItemsSource = states, Width = 105,
                SelectedIndex = spot?.Elite switch { true => 2, false => 1, _ => 0 } };
            var save = new CheckBox { Content = "留样", IsVisible = spot != null };
            identity.SelectionChanged += (_, _) => { save.IsChecked = false; };
            location.SelectionChanged += (_, _) => { save.IsChecked = false; save.IsEnabled = location.SelectedIndex == pos; };
            ReviewedUnit Read()
            {
                var (row,col) = slots[Math.Max(0, location.SelectedIndex)];
                return new(row,col,identity.SelectedIndex <= 0 ? "待确认" : (string)identity.SelectedItem!,
                    elite.SelectedIndex switch { 2 => true, 1 => false, _ => null });
            }
            editors.Add((Read,save,spot));
            var grid = new Grid { ColumnDefinitions = new ColumnDefinitions("85,*"), ColumnSpacing = 8 };
            if (spot != null)
            {
                var k = (double)preview.PixelSize.Width / result.Width;
                var box = new PixelRect((int)((spot.X-48)*k), result.Top+(int)((spot.Y-spot.Size-24)*k),
                    (int)(96*k), (int)((spot.Size+30)*k));
                grid.Children.Add(new Image { Source = new CroppedBitmap(preview,box), Width = 84, Height = 94 });
            }
            var fields = new WrapPanel();
            foreach (var control in new Control[] { location, identity, elite, save })
            {
                control.Margin = new Thickness(0,0,6,3);
                fields.Children.Add(control);
            }
            string reason = spot switch
            {
                null => "手动补录",
                { Kind: "unknown" } => "未识别干员",
                { Kind: "nonOperator" } => "疑似召唤物或道具，可改选干员",
                _ => (spot.Tier > 0 ? $"{spot.Tier} 阶" : "阶数被遮挡") + "  ·  " +
                    string.Join("   ",spot.Candidates.Select(c => $"{c.Name} {c.Score:F2}"))
            };
            var details = new StackPanel { Spacing = 4, Children = { fields,
                new TextBlock { Text = reason, TextWrapping = TextWrapping.Wrap, Opacity = .8 } } };
            Grid.SetColumn(details,1);
            grid.Children.Add(details);
            rows.Children.Add(grid);
        }
        foreach (var bench in new[] { false, true })
        {
            var group = result.Units.Where(u => (u.Row < 0) == bench).ToArray();
            if (result.Ready)
                rows.Children.Add(new TextBlock { Text = $"{(bench ? "备战区" : "场上")} · {group.Length} 格",
                    FontWeight = FontWeight.SemiBold });
            foreach (var spot in group) AddRow(spot);
        }
        _report = () => sample with {
            Edits = editors.Select(e => e.Read()).ToArray(),
            Labels = editors.Where(e => e.Save.IsChecked == true && e.Save.IsEnabled)
                .Select(e => e.Read()).Where(u => names.Contains(u.Name)).ToArray()
        };
        add.Click += (_,_) => AddRow(null);
        ReviewedUnit[] Current() => editors.Select(e => e.Read()).Where(u => u.Name != "忽略").ToArray();
        bool Unique(ReviewedUnit[] items)
        {
            if (items.DistinctBy(u => (u.Row,u.Col)).Count() == items.Length) return true;
            message.Text = "位置重复，请调整位置或忽略多余条目";
            return false;
        }
        copy.Click += async (_,_) =>
        {
            var items = Current();
            if (!Unique(items)) return;
            var lines = items.Select(u => $"{Location(u.Row,u.Col)} · {u.Name} · {states[u.Elite is null ? 0 : u.Elite.Value ? 2 : 1]}");
            var text = string.Join("\n",new[] { result.Summary, result.Note }.Concat(lines));
            try
            {
                if (owner.Clipboard == null) throw new InvalidOperationException();
                await owner.Clipboard.SetTextAsync(text);
                message.Text = "已复制当前结果，不含截图和候选";
            }
            catch (Exception) { message.Text = "无法访问剪贴板"; }
        };
        learn.Click += async (_,_) =>
        {
            var corrections = editors.Where(e => e.Save.IsChecked == true && e.Save.IsEnabled)
                .Select(e => e.Read()).ToArray();
            if (corrections.Length == 0 || corrections.Any(c => !names.Contains(c.Name)))
            { message.Text = "请选择正确的干员，并勾选要保存在本机的样本"; return; }
            if (!Unique(corrections)) return;
            learn.IsEnabled = false;
            try
            {
                var n = await GameBridge.RunAsync<int>(new { action = "sceneConfirm", file = path,
                    corrections, result.Collapsed, result.Scale });
                message.Text = $"已在本地保存 {n} 个样本，下次识别生效";
            }
            catch (Exception error) { message.Text = error.Message; }
            finally { learn.IsEnabled = true; }
        };
        import.Click += (_,_) =>
        {
            var items = Current();
            if (Unique(items)) message.Text = _simulator.ImportReview(items);
        };
        foreach (var button in new[] { copy,add,learn,import })
        {
            button.Margin = new Thickness(0,0,8,4);
            controls.Children.Add(button);
        }
        var footer = new StackPanel { Margin = new Thickness(16,6), Spacing = 6, Children = { message,controls } };
        var layout = new DockPanel();
        DockPanel.SetDock(footer,Dock.Bottom);
        layout.Children.Add(footer);
        layout.Children.Add(new ScrollViewer { Content = panel });
        Results.Content = layout;
    }
}

public sealed partial class SimulatorViewModel
{
    internal string ImportReview(ReviewedUnit[] items)
    {
        if (items.Length == 0 || items.Any(i => i.Elite is null || i.Name == "待确认"))
            return "请先确认干员和精锐状态，或忽略不导入的条目";
        var choice = Boards.FirstOrDefault(b => b.Id == "unrestricted");
        if (choice == null || Catalog == null) return "无限制站位尚未加载";
        var draft = _drafts[choice.Id];
        if (draft.Slots.Concat(draft.Bench).Any(slot => slot.Occupied))
            return "无限制站位已有阵容，请先保存并清空该棋盘再导入";
        var changes = new Dictionary<BoardSlot,Unit>();
        foreach (var u in items)
        {
            var op = Catalog.Operators.FirstOrDefault(d => d.Name == u.Name);
            var slot = u.Row < 0 ? draft.Bench.ElementAtOrDefault(u.Col) :
                draft.Slots.FirstOrDefault(s => s.Row == u.Row && s.Col == u.Col && s.Deployable);
            if (slot == null || op == null || FindOperator(op.Id) is not { } card ||
                !changes.TryAdd(slot,new Unit(card,u.Elite == true,"right",[],null)))
                return "存在位置冲突或未知干员，未修改棋盘";
        }
        Board = choice;
        StopFollowing();
        CancelMapTemplatePlacement();
        foreach (var pair in changes) pair.Key.Unit = pair.Value;
        BoardChanged();
        return $"已导入模拟器 {changes.Count} 名干员，默认朝右，未导入装备";
    }
}
