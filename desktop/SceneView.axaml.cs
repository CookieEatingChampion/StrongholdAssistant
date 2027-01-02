using Avalonia.Interactivity;
using Avalonia;
using Avalonia.Controls;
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
    private CurrentRoster? advisedRoster;
    private string? _path;
    private bool _capturing;
    private int viewGeneration;
    private CancellationTokenSource? adviceRequest;
    internal void StopAdvice()
    {
        strategicPlan = null;
        adviceRequest?.Cancel();
        adviceRequest = null;
        AdvisorCards = null;
        AdviceStale = false;
        advisedRoster = null;
        AdvisorText = "";
    }
    private string? advisedContext;
    private AdvicePlan? strategicPlan;
    internal bool CoachPaused => PlanningPaused || ResumeRoster.IsVisible;
    internal void RememberPlan(CurrentRoster live, AdvicePlan? plan)
    {
        if (plan == null) return;
        planSession = live.Session;
        strategicPlan = plan;
    }
    private long planSession;
    private (CurrentRoster Live, MapData Map, LivePlan Plan)? latestFormation;
    private string? FormationFor(CurrentRoster live)
    {
        if (latestFormation is not { } entry || !entry.Live.Matches(live) || entry.Map != _simulator?.SessionMap) return null;
        var plan = entry.Plan;
        return $"{plan.Title} · {plan.Steps.Length} 步 · {plan.Summary}\n{plan.Detail}\n" +
            string.Join("\n",plan.Steps.Select((s,i) => $"{i+1}. {s}"));
    }
    private string[] AdvisorTargets() => _simulator?.HighlightTargets(_simulator.Target == null ? "preferred" : "both") ?? [];
    internal string AdviceContext()
    {
        var p = Monitor.Progress;
        return System.Text.Json.JsonSerializer.Serialize(new { p.Phase, p.MapId, p.Bans, p.Bonds,
            Stage = _simulator?.SessionMap?.Id, Targets = AdvisorTargets() });
    }
    public static readonly StyledProperty<Control?> AdvisorCardsProperty =
        AvaloniaProperty.Register<SceneView, Control?>(nameof(AdvisorCards));
    public Control? AdvisorCards
    {
        get => GetValue(AdvisorCardsProperty);
        private set => SetValue(AdvisorCardsProperty, value);
    }
    public static readonly StyledProperty<bool> AdviceStaleProperty =
        AvaloniaProperty.Register<SceneView, bool>(nameof(AdviceStale));
    public bool AdviceStale
    {
        get => GetValue(AdviceStaleProperty);
        private set => SetValue(AdviceStaleProperty, value);
    }
    public static readonly StyledProperty<string> AdvisorTextProperty =
        AvaloniaProperty.Register<SceneView, string>(nameof(AdvisorText), "");
    public string AdvisorText
    {
        get => GetValue(AdvisorTextProperty);
        private set => SetValue(AdvisorTextProperty, value);
    }

    private static string ArchiveRoot => Path.Combine(GameBridge.ConfigDirectory, "agnet-analysis");

    internal RosterMonitor Monitor { get; } = new();
    private readonly Avalonia.Threading.DispatcherTimer rosterTimer = new() { Interval = TimeSpan.FromMilliseconds(500) };
    private CurrentRoster? displayedRoster;
    private Action? refreshPlanning;
    internal bool PlanningPaused { get; private set; }
    internal void SetPlanningPaused(bool value)
    {
        if (PlanningPaused == value) return;
        PlanningPaused = value;
        CancelPlan();
        refreshPlanning?.Invoke();
    }

    internal bool Listening
    {
        get => ListenRoster.IsChecked == true;
        set
        {
            // The companion owns the listener until the user exits the session.
            ListenRoster.IsEnabled = !value;
            ListenRoster.IsChecked = value;
        }
    }
    private int priorityIndex;
    private bool flexiblePlanning = true;
    internal void MapChanged()
    {
        if (displayedRoster != null && !PlanningPaused && !ResumeRoster.IsVisible && Monitor.Snapshot().Roster != null)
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
            if (_path != null) PauseSync();
            Monitor.Start();
            rosterTimer.Start();
        }
        else
        {
            ResumeRoster.IsVisible = false;
            rosterTimer.Stop();
            Monitor.Stop();
            ClearLiveView();
        }
        RosterStatus.Text = Monitor.Failure ?? "";
    }

    internal void ClearLiveView()
    {
        CancelPlan();
        stackStatsRequest?.Cancel();
        viewGeneration++;
        StopAdvice();
        StackStatistics.IsVisible = false;
        StackDetails.Content = null;
        BondRows.Children.Clear();
        stackEvaluation = null;
        lastBonds = [];
        advisedRoster = null;
        AdviceStale = false;
        latestFormation = null;
        AdvisorCards = null;
        AdvisorText = "";
        ResumeRoster.IsVisible = false;
        CaptureActions.IsVisible = Feedback.IsVisible = RosterControls.IsVisible = true;
        _path = null;
        _preview?.Dispose();
        _preview = null;
        refreshPlanning = null;
        displayedRoster = null;
        Results.Content = null;
        Feedback.Text = "";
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
        StopAdvice();
        Monitor.Dispose();
        Results.Content = null;
        stackStatsRequest?.Cancel();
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

    private void PauseSync()
    {
        CancelPlan();
        ResumeRoster.Content = "返回自动同步";
        ResumeRoster.IsVisible = true;
    }

    private void ResumeSync(object? sender, RoutedEventArgs e)
    {
        if (_capturing || !Actions.IsEnabled) return;
        ResumeRoster.IsVisible = false;
        displayedRoster = null;
        Results.Content = null;
        _path = null;
        _preview?.Dispose();
        _preview = null;
        Feedback.Text = "";
        RefreshRoster();
    }

    internal void RefreshRoster()
    {
        var (current, status) = Monitor.Snapshot();
        var previousInvestor = lastBonds.FirstOrDefault(b => b.Name == "投资人")?.Stacks;
        RefreshBonds(Monitor.Progress.Bonds);
        var investorChanged = previousInvestor != lastBonds.FirstOrDefault(b => b.Name == "投资人")?.Stacks;
        if (advisedRoster != null && (current == null || !advisedRoster.SameAdvice(current) || PlanningPaused || advisedContext != AdviceContext()))
        {
            advisedRoster = null;
            AdviceStale = true;
        }
        if (ResumeRoster.IsVisible)
        {
            RosterStatus.Text = (displayedRoster == null ? "截图核对中" :
                current == null || !displayedRoster.Matches(current) ? "修改已保留，原阵容已失效" : "核对中，自动刷新已暂停")
                + " · " + status;
            return;
        }
        RosterStatus.Text = status;
        if (Listening && current == null) RosterControls.IsVisible = true;
        if (current == null)
        {
            if (displayedRoster != null)
            {
                CancelPlan();
                Feedback.Text = "";
            }
            return;
        }
        if (_capturing || !Actions.IsEnabled || _simulator?.Catalog == null ||
            TopLevel.GetTopLevel(this) is not Window) return;
        if (!investorChanged && (ReferenceEquals(current, displayedRoster) || displayedRoster?.Matches(current) == true)) return;
        displayedRoster = current;
        ShowResult(null, null, current.Review(), current);
        Feedback.Text = current.Units.Any(u => u.Elite == null)
            ? "身份待同步 · 可用快捷截图核对" : "棋盘已自动更新";
    }

    private async void CaptureScene(object? sender, RoutedEventArgs e) => await Run();

    internal Task<AdviceReport> AnalyzeAsync(CurrentRoster live, bool useModel, CancellationToken token, bool coach = false, object? history = null)
    {
        var progress = Monitor.Progress;
        return GameBridge.RunAsync<AdviceReport>(new {
            previousPlan = planSession == live.Session ? strategicPlan : null,
            action = "liveAdvice", coach, history, loosePositions = coach ? live.LoosePositions : null, turn = live.Round > 0 ? (int?)live.Round : null,
            units = live.Units, loose = live.Loose, shop = live.Shop, bonds = progress.Bonds, preferred = AdvisorTargets(),
            stage = _simulator?.SessionMap?.Id ?? progress.MapId, bans = progress.Bans, wave = live.Wave, useModel, formation = FormationFor(live)
        }, 30, token, coach);
    }

    internal async Task RequestAdviceAsync(bool useModel = false)
    {
        var (live, status) = Monitor.Snapshot();
        if (live == null && !Monitor.Connected)
        {
            AdvisorText = Listening ? status : "请先启动局内辅助。";
            return;
        }
        AdvisorCards = null;
        AdviceStale = false;
        if (PlanningPaused || Monitor.Progress.Phase != MatchPhase.Prep || ResumeRoster.IsVisible)
        {
            AdvisorText = "等待休整期再生成建议。";
            return;
        }
        if (live == null || (live.Units.Length == 0 && live.Shop == null) || live.Units.Any(u => u.Elite == null))
        {
            AdvisorText = "场上和备战区的身份尚未完整同步。同步后可刷新建议。";
            return;
        }
        if (adviceRequest != null) return;
        advisedRoster = null;
        var generation = viewGeneration;
        using var request = adviceRequest = new CancellationTokenSource();
        AdvisorText = "正在根据实况阵容计算…";
        try
        {
            var context = AdviceContext();
            var advice = await AnalyzeAsync(live, useModel, request.Token);
            if (request.IsCancellationRequested || generation != viewGeneration) return;
            var valid = Monitor.Snapshot().Roster is { } latest && live.SameAdvice(latest) && !PlanningPaused && !ResumeRoster.IsVisible && context == AdviceContext();
            if (valid && _simulator != null)
            {
                AdvisorCards = advice.Render(_simulator);
                RememberPlan(live, advice.Plan);
            }
            AdvisorText = valid
                    ? $"{live.Turn} · 场上 {live.Units.Count(u => u.Row >= 0)} 人 · 备战 {live.Units.Count(u => u.Row < 0)} 人\n{advice.Text}"
                    : "阵容或商店已变化，请刷新建议。";
            advisedContext = context;
            advisedRoster = live;
        }
        catch (Exception ex) { if (!request.IsCancellationRequested && generation == viewGeneration) AdvisorText = ex.Message; }
        finally { if (adviceRequest == request) adviceRequest = null; }
    }

    private async Task Run()
    {
        if (_settings == null || !Actions.IsEnabled || TopLevel.GetTopLevel(this) is not Window) return;
        if (_capturing) { Feedback.Text = "正在截取场面，请稍后再试"; return; }
        if (ListenRoster.IsChecked == true) PauseSync();
        int generation = viewGeneration;
        displayedRoster = null;
        Actions.IsEnabled = false;
        _path = null;
        Results.Content = null;
        _preview?.Dispose();
        _preview = null;
        SceneArchive? archive = null;
        _capturing = true;
        try
        {
            var device = _settings.Selected;
            archive = new SceneArchive(ArchiveRoot, device.Id) { Source = _settings.RequestedSource() };
            archive.Record("capturing");
            Feedback.Text = "正在记录商店并等待棋盘稳定，请勿操作游戏";
            var frame = await _settings.CaptureAsync(archive.ImagePath, archive.ShopPath);
            archive.Paired = frame.Paired;
            archive.CaptureNote = frame.CaptureNote;
            archive.Source = archive.Source.WithFrame(frame);
            var path = archive.ImagePath;
            if (generation != viewGeneration) return;
            _path = path;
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
            if (generation != viewGeneration) return;
            ShowResult(path, _preview, result);
            Feedback.Text = "识别完成 · 截图和结果已归档";
        }
        catch (Exception error)
        {
            if (generation != viewGeneration) return;
            Feedback.Text = error.Message;
            try { archive?.Record("failed", error: error.Message); }
            catch (Exception io) { Feedback.Text += $" · 归档失败 {io.Message}"; }
        }
        finally { _capturing = false; Actions.IsEnabled = true; }
    }

    private void ShowResult(string? path, Bitmap? preview, SceneReview result, CurrentRoster? live = null)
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
        var message = new TextBlock { TextWrapping = TextWrapping.Wrap, Text = result.Note };
        var controls = new WrapPanel();
        var priority = new ComboBox { Name = "LivePriority", ItemsSource = PlacementPreview.Priorities,
            SelectedIndex = priorityIndex, IsVisible = live != null, MinWidth = 145 };
        var flexible = new CheckBox { Content = "智能均衡", IsChecked = flexiblePlanning, IsVisible = live != null };
        ToolTip.SetTip(flexible, "保留优先盟约收益，通常保留 95% 总层数。华法琳受益者仅转向且预计收益更高时可放宽至 90%。取消后使用极限叠层。");
        var learn = new Button { Content = "保存勾选样本", IsVisible = result.Ready && live == null };
        var add = new Button { Content = "补录干员", IsVisible = result.Ready && live == null };
        var editors = new List<(Func<ReviewedUnit> Read, CheckBox Save, SceneSpot? Spot)>();
        var slots = Enumerable.Range(0,4).SelectMany(r => Enumerable.Range(1,7).Select(c => (row:r,col:c)))
            .Concat(Enumerable.Range(0,10).Select(c => (row:-1,col:c))).ToArray();
        var names = catalog.Operators.OrderBy(op => op.Tier).ThenBy(op => op.Name).Select(op => op.Name).ToArray();
        var states = new[] { "待确认", "普通", "精锐" };
        CaptureActions.IsVisible = Feedback.IsVisible = RosterControls.IsVisible = live == null;
        stackStatsRequest?.Cancel();
        StackStatistics.IsVisible = live != null;
        StackDetails.Content = null;
        if (live != null)
        {
            lastBonds = Monitor.Progress.Bonds;
            var stats = new StackPanel { Spacing = 5 };
            var loose = live.Loose ?? [];
            var worn = live.Units.SelectMany(u => u.Equipment.Select(e => $"{e}（{u.Name}）")).ToArray();
            stats.Children.Add(new TextBlock {
                Text = $"装备区 · 合计 {loose.Length + worn.Length} 件", FontWeight = FontWeight.SemiBold });
            stats.Children.Add(new TextBlock { TextWrapping = TextWrapping.Wrap,
                Text = $"未穿戴 {loose.Length} 件  " + string.Join("、", loose) });
            stats.Children.Add(new TextBlock { TextWrapping = TextWrapping.Wrap,
                Text = $"已穿戴 {worn.Length} 件  " + string.Join("、", worn) });
            StackDetails.Content = stats;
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
        var compare = new Button { Content = "叠层推荐", IsVisible = false };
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
            if (spot != null && preview != null)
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
            if (live == null) foreach (var spot in group) AddRow(spot);
        }
        void RefreshBoard()
        {
            if (live == null) return;
            comparing = false;
            compare.Content = "叠层推荐";
            if (ResumeRoster.IsVisible) { compare.IsVisible = false; info.Text = "手动核对中，已暂停推荐"; }
            board.Content = RosterBoard(Current());
            _ = UpdateStackStatsAsync(Current(), live.Round, false);
        }
        RefreshBoard();
        refreshPlanning = null;
        if (live != null)
        {
            summary.Children.Add(info);
            var variants = new WrapPanel { ItemSpacing = 5 };
            var route = new SelectableTextBlock();
            var steps = new Expander { Content = new ScrollViewer { Content = route, MaxHeight = 140 }, IsVisible = false };
            summary.Children.Add(variants);
            summary.Children.Add(steps);
            void Present(LivePlan first)
            {
                if (_simulator?.SessionMap is { } map) latestFormation = (live,map,first);
                void Select(LivePlan plan, bool show)
                {
                    suggestion = plan.Units;
                    info.Text = plan.Summary;
                    ToolTip.SetTip(info, plan.Detail);
                    steps.Header = $"{plan.Title} · 最少 {plan.Steps.Length} 步";
                    steps.IsVisible = true;
                    route.Text = "拖动含选向或交换计一步，原地转向计一步，忽略备战顺序。行列从左上角起。\n" +
                        string.Join("\n",plan.Steps.Select((s,i) => $"{i+1}. {s}"));
                    if (!show) return;
                    comparing = true;
                    compare.Content = "返回实况";
                    board.Content = RosterBoard(plan.Units, threats:plan.Threats);
                    _ = UpdateStackStatsAsync(plan.Units, live.Round, true);
                }
                foreach (var plan in first.Options.Prepend(first))
                {
                    var button = new Button { Content = $"{plan.Title} · {plan.Steps.Length}步" };
                    button.Click += (_,_) =>
                    {
                        if (!PlanningPaused && !ResumeRoster.IsVisible && Monitor.Snapshot().Roster is { } current && live.Matches(current))
                            Select(plan,true);
                    };
                    variants.Children.Add(button);
                }
                Select(first,false);
            }
            refreshPlanning = () =>
            {
                latestFormation = null;
                variants.Children.Clear();
                steps.IsVisible = false;
                flexible.IsEnabled = priority.IsEnabled = !PlanningPaused;
                if (PlanningPaused)
                {
                    compare.IsEnabled = false;
                    return;
                }
                compare.IsEnabled = true;
                if (CoachOwnsBoard?.Invoke(live)==true)
                {
                    info.Text="AI 教练已接管站位，请在教练页查看完整计划";
                    return;
                }
                if (Monitor.Snapshot().Roster is { } latest && live.Matches(latest) && !ResumeRoster.IsVisible)
                    _ = SuggestAsync(live, compare, info, Present);
            };
            refreshPlanning();
            flexible.IsCheckedChanged += (_,_) =>
            {
                flexiblePlanning = flexible.IsChecked == true;
                if (comparing) RefreshBoard();
                suggestion = null;
                compare.IsVisible = false;
                refreshPlanning?.Invoke();
            };
            priority.SelectionChanged += (_,_) =>
            {
                if (priority.SelectedIndex < 0 || priorityIndex == priority.SelectedIndex) return;
                priorityIndex = priority.SelectedIndex;
                if (comparing) RefreshBoard();
                suggestion = null;
                compare.IsVisible = false;
                refreshPlanning?.Invoke();
            };
            compare.Click += (_,_) =>
            {
                if (PlanningPaused || suggestion == null || Monitor.Snapshot().Roster is not { } latest || !live.Matches(latest)) return;
                if (comparing) RefreshBoard();
                else
                {
                    comparing = true;
                    compare.Content = "返回实况";
                    board.Content = RosterBoard(suggestion);
                    _ = UpdateStackStatsAsync(suggestion, live.Round, true);
                }
            };
        }
        add.Click += (_,_) =>
        {
            AddRow(null);
        };
        ReviewedUnit[] Current() => live == null
            ? editors.Select(e => e.Read()).Where(u => u.Name != "忽略").ToArray()
            : live.Units.Select(u => new ReviewedUnit(u.Row,u.Col,u.Name,u.Elite,u.Direction,u.Equipment)).ToArray();
        bool Unique(ReviewedUnit[] items)
        {
            if (items.DistinctBy(u => (u.Row,u.Col)).Count() == items.Length) return true;
            message.Text = "位置重复，请调整位置或忽略多余条目";
            return false;
        }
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
        foreach (var control in new Control[] { compare, priority, flexible, add, learn }) controls.Children.Add(control);
        controls.ItemSpacing = 8;
        var footer = new WrapPanel { Margin = new Thickness(6,3), ItemSpacing = 8, Children = { controls, message } };
        message.IsVisible = live == null;
        var layout = new DockPanel();
        DockPanel.SetDock(footer,Dock.Bottom);
        layout.Children.Add(footer);
        if (live == null)
            layout.Children.Add(new ScrollViewer { Content = panel, MaxHeight = 320 });
        else
        {
            DockPanel.SetDock(panel, Dock.Top);
            layout.Children.Add(panel);
            board.Margin = new Thickness(1,0,1,3);
            layout.Children.Add(board);
        }
        Results.Content = layout;
    }
}
