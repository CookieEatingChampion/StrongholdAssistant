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
    string Name, bool? Elite, UnitCandidate[] Candidates, string Kind = "operator",
    string? Direction = null, string[]? Equipment = null);
internal sealed record SceneBond(string Name, bool? Active, int? Stacks, bool ActivationOnly = false);
internal sealed record SceneReview(string Summary, string Note, bool Ready, int Width, int Top,
    double Scale, bool Collapsed, SceneSpot[] Units, SceneBond[] Bonds,
    string? Advice = null, string[]? Economy = null, System.Text.Json.JsonElement? Shop = null);
internal sealed record ReviewedUnit(int Row, int Col, string Name, bool? Elite,
    string? Direction = null, string[]? Equipment = null);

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
    private static string ArchiveRoot => Path.Combine(GameBridge.ConfigDirectory, "agnet-analysis");

    internal RosterMonitor Monitor { get; } = new();
    private readonly Avalonia.Threading.DispatcherTimer rosterTimer = new() { Interval = TimeSpan.FromMilliseconds(500) };
    private CurrentRoster? displayedRoster;
    internal bool PlanningPaused { get; private set; }
    internal void SetPlanningPaused(bool value)
    {
        if (PlanningPaused == value) return;
        PlanningPaused = value;
        CancelPlan();
        MapChanged();
    }

    internal bool Listening { get => ListenRoster.IsChecked == true; set => ListenRoster.IsChecked = value; }
    internal event Action? DraftImported;
    internal void MapChanged()
    {
        if (displayedRoster != null && !ResumeRoster.IsVisible)
        {
            CancelPlan();
            displayedRoster = null;
            Results.Content = null;
            RefreshRoster();
        }
    }

    public SceneView()
    {
        InitializeComponent();
        rosterTimer.Tick += (_, _) => RefreshRoster();
    }

    private void ToggleRoster(object? sender, RoutedEventArgs e)
    {
        if (ListenRoster.IsChecked == true)
        {
            if (_path != null) PauseSync(false);
            Monitor.Start();
            rosterTimer.Start();
        }
        else
        {
            ResumeRoster.IsVisible = false;
            rosterTimer.Stop();
            CancelPlan();
            Monitor.Stop();
            if (displayedRoster != null)
            {
                displayedRoster = null;
                Results.Content = null;
                Feedback.Text = "本局阵容已清除";
            }
        }
        RosterStatus.Text = Monitor.Status;
    }

    internal void Attach(SimulatorViewModel simulator, SettingsView settings)
    {
        _simulator = simulator;
        _settings = settings;
        Actions.IsEnabled = true;
    }

    public void Dispose()
    {
        rosterTimer.Stop();
        CancelPlan();
        Monitor.Dispose();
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

    private void PauseSync(bool editing)
    {
        CancelPlan();
        ResumeRoster.Content = editing ? "放弃修改并恢复同步" : "返回自动同步";
        ResumeRoster.IsVisible = true;
    }

    private void ResumeSync(object? sender, RoutedEventArgs e)
    {
        if (_capturing || !Actions.IsEnabled) return;
        ResumeRoster.IsVisible = false;
        displayedRoster = null;
        Results.Content = null;
        _path = null;
        _archive = null;
        _preview?.Dispose();
        _preview = null;
        Retry.IsEnabled = false;
        Feedback.Text = "等待对局同步";
        RefreshRoster();
    }

    internal void RefreshRoster()
    {
        var (current, status) = Monitor.Snapshot();
        if (ResumeRoster.IsVisible)
        {
            RosterStatus.Text = (displayedRoster == null ? "截图核对中" :
                current == null || !displayedRoster.Matches(current) ? "修改已保留，原阵容已失效" : "核对中，自动刷新已暂停")
                + " · " + status;
            return;
        }
        RosterStatus.Text = status;
        if (current == null)
        {
            if (displayedRoster != null)
            {
                CancelPlan();
                displayedRoster = null;
                Results.Content = null;
                Feedback.Text = "等待同步 · 可直接使用快捷截图";
            }
            return;
        }
        if (_capturing || !Actions.IsEnabled || _simulator?.Catalog == null ||
            TopLevel.GetTopLevel(this) is not Window owner) return;
        if (ReferenceEquals(current, displayedRoster) || displayedRoster?.Matches(current) == true) return;
        displayedRoster = current;
        ShowResult(null, null, current.Review(), owner, current);
        Feedback.Text = current.Units.Any(u => u.Elite == null)
            ? "身份待同步 · 可用快捷截图核对" : "棋盘已自动更新";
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
        if (ListenRoster.IsChecked == true) PauseSync(false);
        displayedRoster = null;
        Actions.IsEnabled = false;
        Retry.IsEnabled = false;
        _path = null;
        _archive = null;
        Results.Content = null;
        _preview?.Dispose();
        _preview = null;
        try
        {
            if (path == null)
            {
                var device = _settings.Selected;
                archive = new SceneArchive(ArchiveRoot, device.Id) { Source = _settings.RequestedSource() };
                archive.Record("capturing");
                Feedback.Text = "正在记录商店并等待棋盘稳定，请勿操作游戏";
                _capturing = true;
                try
                {
                    var frame = await _settings.CaptureAsync(archive.ImagePath, archive.ShopPath);
                    archive.Paired = frame.Paired;
                    archive.CaptureNote = frame.CaptureNote;
                    archive.Source = archive.Source.WithFrame(frame);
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
            Results.Content = new Image { Source = _preview, Stretch = Stretch.Uniform };
            var result = await GameBridge.RunAsync<SceneReview>(new { action = "sceneReview", file = path,
                shopFile = archive is { Paired: true } ? archive.ShopPath : null }, 150);
            if (archive?.CaptureNote is { Length: > 0 } captureNote)
                result = result with { Note = captureNote + " · " + result.Note };
            archive?.Record("completed", result);
            archive = null;
            ShowResult(path, _preview, result, owner);
            Feedback.Text = _archive == null ? "识别完成 · 手动导入" : "识别完成 · 截图和结果已归档";
        }
        catch (Exception error)
        {
            Feedback.Text = error.Message;
            try { archive?.Record("failed", error: error.Message); }
            catch (Exception io) { Feedback.Text += $" · 归档失败 {io.Message}"; }
        }
        finally { Actions.IsEnabled = true; }
    }

    private void ShowResult(string? path, Bitmap? preview, SceneReview result, Window owner, CurrentRoster? live = null)
    {
        if (_simulator?.Catalog is not { } catalog) return;
        var panel = new StackPanel { Spacing = 6, Margin = new Thickness(live == null ? 18 : 6) };
        var header = new Grid { ColumnDefinitions = new ColumnDefinitions("*,*"), ColumnSpacing = 12 };
        var summary = new StackPanel { Spacing = 6 };
        summary.Children.Add(new TextBlock { Text = result.Summary.Split('\n')[0], FontWeight = FontWeight.Bold });
        if (live == null && result.Bonds.Length == 0)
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
        Grid.SetColumnSpan(summary, live == null ? 1 : 2);
        Grid.SetColumn(summary, live == null ? 1 : 0);
        if (preview != null) header.Children.Add(new Image { Source = preview, Stretch = Stretch.Uniform, MaxHeight = 235 });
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
        var board = new ContentControl { HorizontalContentAlignment = Avalonia.Layout.HorizontalAlignment.Stretch };
        var fieldsByUnit = new List<ComboBox>();
        var message = new TextBlock { TextWrapping = TextWrapping.Wrap, Text = result.Note };
        var controls = new WrapPanel();
        var copy = new Button { Content = "复制纯文本" };
        var learn = new Button { Content = "保存勾选样本", IsVisible = result.Ready && live == null };
        var import = new Button { Content = _simulator.SessionMap is { } map ? $"导入{map.Name}草稿" : "导入无限制站位", IsVisible = result.Ready };
        var add = new Button { Content = "补录干员", IsVisible = result.Ready };
        var editors = new List<(Func<ReviewedUnit> Read, CheckBox Save, SceneSpot? Spot)>();
        var slots = Enumerable.Range(0,4).SelectMany(r => Enumerable.Range(1,7).Select(c => (row:r,col:c)))
            .Concat(Enumerable.Range(0,10).Select(c => (row:-1,col:c))).ToArray();
        var names = catalog.Operators.OrderBy(op => op.Tier).ThenBy(op => op.Name).Select(op => op.Name).ToArray();
        var states = new[] { "待确认", "普通", "精锐" };
        if (live != null)
        {
            var split = new Grid { ColumnDefinitions = new ColumnDefinitions("1.7*,*"), ColumnSpacing = 16 };
            split.Children.Add(board);
            var check = new StackPanel { Spacing = 8, Children = {
                new TextBlock { Text = "核对干员", FontWeight = FontWeight.Bold, FontSize = 17 },
                new TextBlock { Text = "点击棋子定位到对应条目。问号表示身份待确认。", TextWrapping = TextWrapping.Wrap, Opacity = .8 },
                new ScrollViewer { MaxHeight = 254, Content = rows }
            } };
            Grid.SetColumn(check,1);
            split.Children.Add(check);
            panel.Children.Add(split);
        }
        else if (result.Ready)
        {
            panel.Children.Add(new TextBlock { Text = "场上与备战区",
                FontSize = 18, FontWeight = FontWeight.Bold });
            panel.Children.Add(new TextBlock { Text = "候选分数来自模型或模板，仅供核对。可更换位置、姓名和精锐状态，误检请选“忽略”。",
                TextWrapping = TextWrapping.Wrap });
            panel.Children.Add(rows);
        }

        ReviewedUnit[]? suggestion = null;
        bool comparing = false;
        var compare = new Button { Content = "推荐站位", IsVisible = false };
        var info = new TextBlock { TextWrapping = TextWrapping.Wrap };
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
            var save = new CheckBox { Content = "留样", IsVisible = spot != null && live == null };
            identity.SelectionChanged += (_, _) => { save.IsChecked = false; };
            location.SelectionChanged += (_, _) => { save.IsChecked = false; save.IsEnabled = location.SelectedIndex == pos; };
            ReviewedUnit Read()
            {
                var (row,col) = slots[Math.Max(0, location.SelectedIndex)];
                return new(row,col,identity.SelectedIndex <= 0 ? "待确认" : (string)identity.SelectedItem!,
                    elite.SelectedIndex switch { 2 => true, 1 => false, _ => null },
                    spot?.Direction, identity.SelectedItem as string == spot?.Name ? spot?.Equipment : null);
            }
            editors.Add((Read,save,spot));
            var grid = new Grid { ColumnDefinitions = new ColumnDefinitions(live == null ? "85,*" : "0,*"), ColumnSpacing = live == null ? 8 : 0 };
            if (live != null)
            {
                fieldsByUnit.Add(identity);
                location.Width = 178;
                identity.Width = 160;
                elite.Width = 132;
                foreach (var field in new[] { location, identity, elite })
                    field.SelectionChanged += (_,_) => { PauseSync(true); RefreshBoard(); };
            }
            else if (spot != null && preview != null)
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
                { Kind: "live" } => string.Join(" · ", new[] {
                    spot.Elite == null ? "仅有位置，身份待同步" : names.Contains(spot.Name) ? spot.Name : "未收录干员，请核对",
                    spot.Row < 0 ? "" : spot.Direction switch {
                        "up" => "朝上", "right" => "朝右", "down" => "朝下", "left" => "朝左", _ => "朝向未知" },
                    string.Join("、", spot.Equipment ?? []) }.Where(t => t.Length > 0)),

                { Kind: "unknown" } => "未识别干员",
                { Kind: "nonOperator" } => "疑似召唤物或道具，可改选干员",
                _ => (spot.Tier > 0 ? $"{spot.Tier} 阶" : "阶数被遮挡") + "  ·  " +
                    string.Join("   ",spot.Candidates.Select(c => $"{c.Name} {c.Score:F2}"))
            };
            var note = new TextBlock { Text = reason, TextWrapping = TextWrapping.Wrap, Opacity = .8 };
            if (live != null)
            {
                void UpdateNote()
                {
                    var unit = Read();
                    note.Text = string.Join(" · ", new[] {
                        unit.Name == "待确认" ? "身份待确认" : unit.Name,
                        unit.Row < 0 ? "备战区" : unit.Direction switch
                        { "up" => "朝上", "right" => "朝右", "down" => "朝下", "left" => "朝左", _ => "朝向未知" },
                        string.Join("、", unit.Equipment ?? [])
                    }.Where(t => t.Length > 0));
                }
                identity.SelectionChanged += (_,_) => UpdateNote();
                location.SelectionChanged += (_,_) => UpdateNote();
            }
            var details = new StackPanel { Spacing = 4, Children = { fields, note } };
            Grid.SetColumn(details,1);
            grid.Children.Add(details);
            rows.Children.Add(grid);
        }
        foreach (var bench in new[] { false, true })
        {
            var group = result.Units.Where(u => (u.Row < 0) == bench).ToArray();
            if (result.Ready && live == null)
                rows.Children.Add(new TextBlock { Text = $"{(bench ? "备战区" : "场上")} · {group.Length} 格",
                    FontWeight = FontWeight.SemiBold });
            foreach (var spot in group) AddRow(spot);
        }
        void RefreshBoard()
        {
            if (live == null) return;
            comparing = false;
            compare.Content = "推荐站位";
            if (ResumeRoster.IsVisible) { compare.IsVisible = false; info.Text = "手动核对中，已暂停推荐"; }
            board.Content = RosterBoard(Current(), (r,c) =>
            {
                int index = editors.FindIndex(e =>
                {
                    var unit = e.Read();
                    return unit.Name != "忽略" && unit.Row == r && unit.Col == c;
                });
                if (index < 0) return;
                fieldsByUnit[index].BringIntoView();
                fieldsByUnit[index].Focus();
            });
        }
        RefreshBoard();
        if (live != null)
        {
            summary.Children.Add(info);
            if (PlanningPaused) info.Text = "当前阶段暂停叠层计算";
            else _ = SuggestAsync(live, compare, info, plan => suggestion = plan);
            compare.Click += (_,_) =>
            {
                if (suggestion == null || Monitor.Snapshot().Roster is not { } latest || !live.Matches(latest)) return;
                if (comparing) RefreshBoard();
                else
                {
                    comparing = true;
                    compare.Content = "返回实况";
                    board.Content = RosterBoard(suggestion, (_,_) => compare.RaiseEvent(new RoutedEventArgs(Button.ClickEvent)));
                }
                rows.IsEnabled = add.IsEnabled = !comparing;
                import.Content = comparing ? "导入推荐草稿" : _simulator.SessionMap is { } m ? $"导入{m.Name}草稿" : "导入无限制站位";
            };
        }
        add.Click += (_,_) =>
        {
            int before = editors.Count;
            AddRow(null);
            if (live != null && editors.Count > before) PauseSync(true);
            RefreshBoard();
        };
        ReviewedUnit[] Current() => editors.Select(e => e.Read()).Where(u => u.Name != "忽略").ToArray();
        bool Unique(ReviewedUnit[] items)
        {
            if (items.DistinctBy(u => (u.Row,u.Col)).Count() == items.Length) return true;
            message.Text = "位置重复，请调整位置或忽略多余条目";
            return false;
        }
        copy.Click += async (_,_) =>
        {
            var items = comparing ? suggestion! : Current();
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
            var items = comparing ? suggestion! : Current();
            if (!Unique(items)) return;
            if (live != null)
            {
                try
                {
                    if (!live.Matches(Monitor.Read()))
                    { message.Text = "局面已有变化，请恢复自动同步后再导入"; return; }
                }
                catch (InvalidDataException)
                { message.Text = "快照已失效，请等待新的阵容同步"; return; }
            }
            message.Text = _simulator.ImportReview(items, live != null);
            if (message.Text.StartsWith("已导入")) DraftImported?.Invoke();
        };
        foreach (var button in new[] { compare,copy,add,learn,import })
        {
            button.Margin = new Thickness(0,0,8,4);
            controls.Children.Add(button);
        }
        var footer = new WrapPanel { Margin = new Thickness(6,3), ItemSpacing = 8, Children = { controls,message } };
        var layout = new DockPanel();
        DockPanel.SetDock(footer,Dock.Bottom);
        layout.Children.Add(footer);
        layout.Children.Add(new ScrollViewer { Content = panel });
        Results.Content = layout;
    }
}

public sealed partial class SimulatorViewModel
{
    internal string ImportReview(ReviewedUnit[] items, bool live = false)
    {
        if (items.Length == 0 || items.Any(i => i.Elite is null || i.Name == "待确认"))
            return "请先确认干员和精锐状态，或忽略不导入的条目";
        var choice = Boards.FirstOrDefault(b => b.Id == (SessionMap?.Id ?? "unrestricted"));
        if (choice == null || Catalog == null) return "无限制站位尚未加载";
        var draft = _drafts[choice.Id];
        if (draft.Slots.Concat(draft.Bench).Any(slot => slot.Occupied))
            return $"{choice.Name}已有阵容，请先保存并清空该棋盘再导入";
        if ((live || SessionMap != null) && (IsPlacingMapTemplate || Slots.Concat(Bench).Any(s => s.Occupied)))
            return "当前棋盘有未清空的阵容，请先保存并新建模板再导入";
        var changes = new Dictionary<BoardSlot,Unit>();
        var skipped = new HashSet<string>();
        var defaultFacing = 0;
        foreach (var u in items)
        {
            var op = Catalog.Operators.FirstOrDefault(d => d.Name == u.Name);
            var slot = u.Row < 0 ? draft.Bench.ElementAtOrDefault(u.Col) :
                live ? draft.Slots.FirstOrDefault(s => s.Index == u.Row * draft.Columns + u.Col && s.Deployable) :
                draft.Slots.FirstOrDefault(s => s.Row == u.Row && s.Col == u.Col && s.Deployable);
            var gear = new List<EquipmentCard>();
            foreach (var name in u.Equipment ?? [])
                if (gear.Count < 2 && Equipment.FirstOrDefault(e => e.Name == name) is { } equip) gear.Add(equip);
                else skipped.Add(name);
            if (u.Row >= 0 && string.IsNullOrEmpty(u.Direction)) defaultFacing++;
            var direction = string.IsNullOrEmpty(u.Direction) ? "right" : u.Direction;
            if (slot == null || op == null || FindOperator(op.Id) is not { } card ||
                !changes.TryAdd(slot,new Unit(card,u.Elite == true,direction,gear.ToArray(),null)))
                return "存在位置冲突或未知干员，未修改棋盘";
        }
        if (live)
        {
            FinishDeployment(false);
            ChangeBoard(choice);
            SetIdentity(Guid.NewGuid());
        }
        else Board = choice;
        StopFollowing();
        CancelMapTemplatePlacement();
        foreach (var pair in changes) pair.Key.Unit = pair.Value;
        BoardChanged();
        if (live) return $"已导入 {changes.Count} 名干员、{changes.Values.Sum(u => u.Equips.Length)} 件装备" +
            (defaultFacing > 0 ? $" · {defaultFacing} 名干员朝向未知，默认朝右" : "") +
            (skipped.Count > 0 ? " · 未收录装备已跳过：" + string.Join("、", skipped) : "");
        return $"已导入模拟器 {changes.Count} 名干员，默认朝右，未导入装备";
    }
}
