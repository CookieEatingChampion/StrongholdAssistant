using Avalonia;
using Avalonia.Controls;
using Avalonia.Interactivity;
using Avalonia.Media;

namespace StrongholdAssistant.Desktop;

internal sealed record PlannerSnapshot(string Stage, RoundContext Context, CurrentPiece[] Units,
    string[] Preferred, string[] Excluded, SquadBuffData? Buff)
{
    internal static PlannerSnapshot Capture(SimulatorViewModel sim)
    {
        var catalog = sim.Catalog!;
        var map = catalog.Maps.FirstOrDefault(m => m.Id == sim.Board.Id);
        var units = sim.Slots.Concat(sim.Bench).Where(s => s.Occupied).Select(s =>
        {
            var p = s.ToPlacement()!;
            int columns = map?.Columns ?? (sim.IsSimple ? 5 : 9);
            return new CurrentPiece(p.Bench ? -1 : s.Index / columns, p.Bench ? s.Index : s.Index % columns,
                s.Operator!.Name, p.Elite, p.Direction, p.Equips);
        }).ToArray();
        var buff = sim.Slots.FirstOrDefault(s => s.JianleiBuffed);
        return new(sim.Board.Id, sim.Conditions, units, sim.HighlightTargets(sim.Target == null ? "preferred" : "both"),
            catalog.Operators.Where(o => sim.FindOperator(o.Id)?.Banned == true).Select(o => o.Name).ToArray(),
            buff == null || map == null ? null : new(buff.Index / map.Columns,buff.Index % map.Columns,buff.JianleiBonus));
    }

    internal Task<AdviceReport> Run(int turn, int level, int gold, int? upgrade, int free, string[] cards,
        bool useModel, CancellationToken token, AdvicePlan? previousPlan = null) => GameBridge.RunAsync<AdviceReport>(new
        {
            action = "plannerAdvice", previousPlan, stage = Stage, units = Units, preferred = Preferred, turn, useModel,
            context = Context, buff = Buff, excluded = Excluded, level, gold, upgrade, free, cards
        }, 30, token);
}

public sealed partial class MainWindow
{
    private async void TestPlannerAdvice(object? sender, RoutedEventArgs e)
    {
        if (_simulator.Catalog is not { } catalog) return;
        var snapshot = PlannerSnapshot.Capture(_simulator);
        AdvicePlan? previous = null;
        var window = Dialog("小队规划器 · 战术顾问测试", 830, 650);
        var form = new StackPanel { Spacing = 10, Margin = new Thickness(18) };
        window.Content = new ScrollViewer { Content = form };
        var answer = new SelectableTextBlock { TextWrapping = TextWrapping.Wrap, LineHeight = 23 };
        string Names(bool bench) => string.Join("、",snapshot.Units.Where(u => (u.Row < 0) == bench)
            .Select(u => u.Name + (u.Elite == true ? "★" : "") + (u.Equipment.Length > 0 ? $"（{string.Join("、",u.Equipment)}）" : "")));
        form.Children.Add(new TextBlock { TextWrapping = TextWrapping.Wrap,
            Text = $"{_simulator.Board.Name} · 打开时的阵容快照，测试不改动规划器或实况\n场上  {Names(false)}\n备战  {Names(true)}" });
        var numbers = new WrapPanel { ItemSpacing = 10 };
        form.Children.Add(numbers);
        var visuals = new ContentControl();
        NumericUpDown Number(string title, int value, int min, int max)
        {
            var box = new NumericUpDown { Minimum = min, Maximum = max, Value = value, Width = 120, FormatString = "0" };
            numbers.Children.Add(new StackPanel { Spacing = 4, Children = { new TextBlock { Text = title }, box } });
            box.ValueChanged += (_,_) => { visuals.Content = null; answer.Text = "条件已变更，请重新推演。"; };
            return box;
        }
        var turn = Number("回合",snapshot.Context.Turn,1,15);
        var level = Number("商店等级",snapshot.Context.Level,1,6);
        var gold = Number("金币",10,0,999);
        var upgrade = Number("升本价（-1 未知）",-1,-1,999);
        var free = Number("免费刷新",0,0,99);
        var cards = new TextBox { PlaceholderText = "例如 空弦、华法琳、渡桥", TextWrapping = TextWrapping.Wrap };
        cards.TextChanged += (_,_) => { visuals.Content = null; answer.Text = "商品已变更，请重新推演。"; };
        form.Children.Add(new TextBlock { Text = "模拟商店 · 从右往左输入干员名，用顿号分隔，按赛季基础价格计算" });
        form.Children.Add(cards);
        var random = new Button { Content = "随机换一批" };
        var run = new Button { Content = "生成建议" };
        var model = new CheckBox { Content = "大模型解读", IsChecked = false };
        ToolTip.SetTip(model,"开启后向配置的模型发送模拟阵容、经济和候选方案");
        model.IsCheckedChanged += (_,_) => { visuals.Content = null; answer.Text = "解读方式已变更，请重新推演。"; };
        var actions = new WrapPanel { ItemSpacing = 12, Children = { random, run, model } };
        form.Children.Add(actions);
        form.Children.Add(new TextBlock { Text = "规程 20 · 随机干员按剩余副本加权，手填为自定义场景。条形表示候选相对权重，非胜率。", TextWrapping = TextWrapping.Wrap });
        form.Children.Add(visuals);
        form.Children.Add(answer);
        using var cancel = new CancellationTokenSource();
        window.Closed += (_,_) => cancel.Cancel();
        async Task Roll()
        {
            if (level.Value is not decimal value || value != decimal.Truncate(value)) return;
            visuals.Content = null;
            numbers.IsEnabled = cards.IsEnabled = actions.IsEnabled = false;
            try
            {
                var names = await GameBridge.RunAsync<string[]>(new { action = "plannerRoll",
                    level = (int)value, snapshot.Units, snapshot.Excluded },15,cancel.Token);
                cards.Text = string.Join("、",names);
            }
            catch (Exception ex) { answer.Text = ex.Message; }
            finally { numbers.IsEnabled = cards.IsEnabled = actions.IsEnabled = true; }
        }
        random.Click += async (_,_) => await Roll();
        async Task Generate()
        {
            if (new[] { turn,level,gold,upgrade,free }.Any(n => n.Value is not decimal v || v != decimal.Truncate(v)))
            { answer.Text = "请填写完整的整数条件。"; return; }
            var names = (cards.Text ?? "").Split(new[] {'、',',','，',' '},StringSplitOptions.RemoveEmptyEntries);
            numbers.IsEnabled = cards.IsEnabled = actions.IsEnabled = false;
            answer.Text = "正在推演…";
            try
            {
                var report = await snapshot.Run((int)turn.Value!.Value,(int)level.Value!.Value,(int)gold.Value!.Value,
                    upgrade.Value < 0 ? null : (int)upgrade.Value!.Value,(int)free.Value!.Value,names,model.IsChecked == true,cancel.Token,previous);
                if (report.Plan != null) previous = report.Plan;
                visuals.Content = report.Render(_simulator);
                answer.Text = report.Text;
            }
            catch (OperationCanceledException) when (cancel.IsCancellationRequested) { }
            catch (Exception ex) { answer.Text = ex.Message; }
            finally { numbers.IsEnabled = cards.IsEnabled = actions.IsEnabled = true; }
        }
        run.Click += async (_,_) => await Generate();
        window.Opened += async (_,_) => { await Roll(); if (!cancel.IsCancellationRequested && !string.IsNullOrEmpty(cards.Text)) await Generate(); };
        await window.ShowDialog(this);
    }
}
