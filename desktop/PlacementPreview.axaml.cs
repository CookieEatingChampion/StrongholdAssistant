using Avalonia.Controls;
using Avalonia.Interactivity;

namespace StrongholdAssistant.Desktop;

public sealed partial class PlacementPreview : UserControl
{
    private SimulatorViewModel? _simulator;
    private AlphaLayout? _plan;
    private CancellationTokenSource? _running;
    private const string Assumptions = "普通战斗模拟 · 未指定敌人，回合数不会自动选择敌方波次";

    public PlacementPreview() => InitializeComponent();

    public void Attach(SimulatorViewModel simulator)
    {
        _simulator = simulator;
        var current = simulator.Conditions;
        RoundNumber.Value = current.Turn;
        Life.Value = current.Life;
        ShopLevel.Value = current.Level;
        Investor.Value = current.Investor;
        OtherLayers.Value = current.Other;
        foreach (var input in new[] { RoundNumber, Life, ShopLevel, Investor, OtherLayers })
            input.ValueChanged += (_, _) =>
            {
                simulator.SetConditions(new RoundContext((int)(RoundNumber.Value ?? 5), (int)(Life.Value ?? 18),
                    (int)(ShopLevel.Value ?? 5), (int)(Investor.Value ?? 0), (int)(OtherLayers.Value ?? 0)));
                Reset();
            };
        Tiles.Tag = simulator.Columns;
        simulator.RefreshTransfers();
        Transfers.ItemsSource = simulator.VisibleTransfers;
        Priority.ItemsSource = new[] { "无额外优先", "投资人优先", "远见优先", "奇迹优先" };
        Priority.SelectedIndex = 0;
        Mode.ItemsSource = new[] { "AlphaArk", "极限叠层", "均衡站位" };
        Mode.SelectedIndex = 0;
        Budget.ItemsSource = new[] { "快速", "标准", "深度", "极限" };
        Budget.SelectedIndex = 1;
        TargetBond.ItemsSource = new[] { "全部盟约" }.Concat(simulator.Catalog!.Bonds
            .Select(b => b.Name).Where(n => n is not ("独行" or "协防" or "协防干员" or "调和"))).ToArray();
        TargetBond.SelectedIndex = 0;
        PinUnit.IsEnabled = simulator.Inspected is { Occupied: true, Bench: false };
        if (PinUnit.IsEnabled) PinUnit.Content = $"固定{simulator.Inspected!.Operator!.Name}";
        foreach (var box in new[] { Mode, Budget, TargetBond, Priority })
            box.SelectionChanged += (_, _) => Reset();
        foreach (var box in new[] { LockTeam, PinUnit, Reassign })
            box.IsCheckedChanged += (_, _) => Reset();
        simulator.PropertyChanged += SimulatorChanged;
        DetachedFromVisualTree += (_, _) =>
        {
            simulator.PropertyChanged -= SimulatorChanged;
            _running?.Cancel();
        };
        Personnel.IsCheckedChanged += (_, _) => Reset();
        Summons.IsCheckedChanged += (_, _) => Reset();
        Reset();
    }

    private void SimulatorChanged(object? sender, System.ComponentModel.PropertyChangedEventArgs e)
    {
        if (e.PropertyName == nameof(SimulatorViewModel.StackSummary) && (_plan == null || Compare.IsChecked == true))
            ShowBoard();
    }

    private void AddPair(object? sender, RoutedEventArgs e) => ChangePair(sender, 1);
    private void RemovePair(object? sender, RoutedEventArgs e) => ChangePair(sender, -1);

    private void ChangePair(object? sender, int change)
    {
        if (sender is not Button { DataContext: TransferOption pair } || !Run.IsEnabled) return;
        if (_simulator is not { } simulator || change > 0 && pair.Total >= 99) return;
        var source = change < 0 && pair.Count == 0
            ? simulator.TransferOptions.FirstOrDefault(t => t.Item.Grant == pair.Item.Grant && t.Count > 0)
            : pair;
        if (source == null) return;
        source.Count += change;
        simulator.RefreshTransfers();
        Reset();
    }

    private void Reset()
    {
        _plan = null;
        Compare.IsChecked = false;
        Compare.IsEnabled = false;
        Run.Content = "生成站位";
        SearchBar.IsVisible = Mode.SelectedIndex == 1;
        ModelBar.IsVisible = !SearchBar.IsVisible;
        Summons.IsVisible = !SearchBar.IsVisible;
        Status.Text = SearchBar.IsVisible ? "仅计算确定的叠层上限，忽略战斗表现和召唤物" : Assumptions;
        ShowBoard();
    }

    private void ShowBoard()
    {
        if (_simulator is not { } simulator) return;
        bool proposed = _plan != null && Compare.IsChecked != true;
        var slots = proposed ? _plan!.Preview.Slots : simulator.Slots;
        var count = simulator.VisibleTransfers.Sum(t => t.Total);
        var worn = count - simulator.TransferOptions.Sum(t => t.Count);
        var used = proposed ? _plan!.Result.Moves.Count(m => m.Transfer != null) +
            (_plan.Reassign ? 0 : worn) : worn;
        Stock.Text = $"已分配 {used} / {count} 组";
        var evaluation = proposed ? _plan!.Evaluation : simulator.LastEvaluation;
        Bonds.ItemsSource = simulator.ProgressFor(evaluation);
        StackLimit.ItemsSource = SimulatorViewModel.LinesFor(evaluation);
        Tiles.ItemsSource = slots;
        Reserve.ItemsSource = proposed ? _plan!.Preview.Bench : simulator.Bench;
        Capacity.Text = $"上场 {slots.Count(s => s.Occupied)} / {(Personnel.IsChecked == true ? 9 : 8)}";
        MapTitle.Text = simulator.Board.Name + (proposed ? " · 推荐站位" : " · 当前站位");
        Apply.IsEnabled = proposed;
    }

    private async void Generate(object? sender, RoutedEventArgs e)
    {
        if (_simulator is not { } simulator) return;
        Reset();
        ControlsBar.IsEnabled = Run.IsEnabled = Transfers.IsEnabled = false;
        Status.Text = "正在比较候选站位…";
        using var running = new CancellationTokenSource();
        _running = running;
        try
        {
            bool stack = Mode.SelectedIndex == 1;
            var search = new SearchOptions(stack ? "stack" : Mode.SelectedIndex == 2 ? "balanced" : "alpha",
                new[] { 1, 3, 10, 60 }[Budget.SelectedIndex],
                stack && TargetBond.SelectedIndex > 0 ? TargetBond.SelectedItem as string : null,
                stack && LockTeam.IsChecked == true, stack && PinUnit.IsChecked == true ? simulator.Inspected : null,
                !stack || Reassign.IsChecked == true,
                stack && Priority.SelectedIndex > 0 ? ((string)Priority.SelectedItem!)[..^2] : null);
            _plan = await simulator.GeneratePlacementAsync(Personnel.IsChecked == true, !stack && Summons.IsChecked == true, search, running.Token);
            Compare.IsEnabled = true;
            Run.Content = "重新生成";
            Status.Text = Summons.IsChecked == true
                ? $"召唤物 {_plan.Result.Summons.Length} / {_plan.Result.SummonTotal}　·　{Assumptions}"
                : Assumptions;
            var r = _plan.Result;
            if (stack)
            {
                var proof = r.Optimal ? "已证明最优" : "当前最佳";
                var upper = r.Bound is int b ? $" · 上界 {b} · 差距 {(b-r.Score!.Value)*100d/Math.Max(b,1):0.#}%" : "";
                var priority = search.Priority == null ? "" : $"{search.Priority}优先 {r.PriorityScore} · ";
                Status.Text = $"{proof} · {priority}{search.Target ?? "合计"} {r.Score}{upper} · {r.Method} · {r.Trials} 次复核 · {r.Elapsed:0.00} 秒";
            }
            else if (r.Method == "均衡")
                Status.Text = $"均衡 · 叠层 {r.Score} · 模型评分 {r.Rating} · {r.Trials} 个候选 · {Assumptions}";
            ShowBoard();
        }
        catch (Exception ex) { Status.Text = ex.Message; }
        finally
        {
            _running = null;
            ControlsBar.IsEnabled = Run.IsEnabled = Transfers.IsEnabled = true;
        }
    }

    private void CompareChanged(object? sender, RoutedEventArgs e) => ShowBoard();

    private void ApplyLayout(object? sender, RoutedEventArgs e)
    {
        if (_plan == null || _simulator == null || Compare.IsChecked == true) return;
        try
        {
            _simulator.ApplyPlacement(_plan);
            CloseWindow();
        }
        catch (InvalidOperationException ex) { Reset(); Status.Text = ex.Message; }
    }

    private void Cancel(object? sender, RoutedEventArgs e) => CloseWindow();
    private void CloseWindow() => (TopLevel.GetTopLevel(this) as Window)?.Close();
}
