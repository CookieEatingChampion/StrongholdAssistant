// Integration test with the local AlphaArk service running on port 8850.
using Avalonia;
using Avalonia.Controls;
using Avalonia.Headless;
using Avalonia.Input;
using Avalonia.Interactivity;
using Avalonia.Threading;
using Avalonia.VisualTree;
using StrongholdAssistant.Desktop;

Environment.SetEnvironmentVariable("STRONGHOLD_CONFIG_DIR", Path.Combine(AppContext.BaseDirectory,"test-config", Guid.NewGuid().ToString("N")));
if (args.Contains("--alpha-packages")) { AlphaPackageTests.Run(); return; }
if (args.Contains("--window-icon"))
{
    WindowIconTests.Run();
    return;
}
AppBuilder.Configure<App>().UseSkia()
    .UseHeadless(new AvaloniaHeadlessPlatformOptions { UseHeadlessDrawing = false })
    .SetupWithoutStarting();

void Until(Func<bool> done)
{
    var end = DateTime.UtcNow.AddSeconds(30);
    while (!done())
    {
        if (DateTime.UtcNow > end) throw new TimeoutException();
        Dispatcher.UIThread.RunJobs();
        Thread.Sleep(10);
    }
}
using var sim = new SimulatorViewModel();
if (args.Contains("--diagnostics"))
{
    DiagnosticTests.Run(Until);
    return;
}
var loading = sim.LoadAsync();
Until(() => loading.IsCompleted);
loading.GetAwaiter().GetResult();
if (sim.Error.Length > 0) throw new Exception(sim.Error);
if (args.Contains("--coach"))
{
    CoachTests.Run(sim);
    return;
}
if (args.Contains("--current-roster"))
{
    CurrentRosterTests.Run(sim, predicate => Until(predicate));
    return;
}
if (args.Contains("--templates"))
{
    TemplateTests.Run(sim, Until);
    return;
}
sim.Board = sim.Boards.Single(b => b.Id == "act3autochess_m11");
OperatorCard Card(string name) => sim.VisibleOperators.Single(o => o.Name == name);
sim.MainFilter = "莱塔尼亚";
if (sim.VisibleOperatorGroups.Count != 1 || sim.VisibleOperatorGroups[0].HasTier ||
    sim.VisibleOperators.Select(o => o.Tier).Distinct().Count() < 2) throw new Exception("筛选结果仍分阶");
if (!sim.VisibleOperators.Select(o => o.Tier).SequenceEqual(sim.VisibleOperators.Select(o => o.Tier).Order()))
    throw new Exception("筛选后未按阶数升序");
sim.MainFilter = sim.MainChoices[0];
var demo = sim.Slots.Single(s => s.Row == 2 && s.Col == 3);
sim.Place(Card("空弦"), demo);
sim.EquipTransfer(sim.VisibleTransfers.Single(t => t.Item.Grant == "灵巧"), demo);
sim.EquipTransfer(sim.VisibleTransfers.Single(t => t.Item.Grant == "莱塔尼亚"), demo);
if (demo.LeftEquipment?.Name != "变形同构体" || demo.RightEquipment?.Grant != "莱塔尼亚")
    throw new Exception("替换组合失败");
sim.Unequip(demo);
if (demo.HasEquipment) throw new Exception("组合卸下不完整");
sim.Clear();
var roster = new (string Name, int Row, int Col, string Dir)[] {
    ("Mon3tr",1,6,"right"), ("凛御银灰",1,7,"down"), ("空弦",2,3,"right"),
    ("华法琳",2,5,"right"), ("佩佩",2,7,"right"), ("阿米娅",3,6,"up")
};
foreach (var p in roster)
{
    var slot = sim.Slots.Single(s => s.Row == p.Row && s.Col == p.Col);
    sim.Place(Card(p.Name), slot);
    if (p.Name != "空弦") sim.ToggleElite(slot);
    sim.Face(slot, p.Dir);
}
sim.Place(Card("渡桥"), sim.Bench[1]);
sim.Equip(sim.Equipment.First(), sim.Slots.First(s => s.Occupied));
string State(IEnumerable<BoardSlot> cells) => string.Join("|", cells.Where(s => s.Occupied)
    .Select(s => $"{s.Index},{s.Row},{s.Col},{s.Operator!.Name},{s.Elite},{s.Facing},{s.EquipmentLabel}"));
string Inventory() => string.Join("|", sim.Slots.Concat(sim.Bench).Where(s => s.Occupied)
    .Select(s => $"{s.Operator!.Name},{s.Elite},{s.EquipmentLabel}").Order());
if (args.Contains("--planner-advisor"))
{
    var original = State(sim.Slots);
    var snapshot = PlannerSnapshot.Capture(sim);
    var advice = snapshot.Run(5,6,10,null,0,["空弦","华法琳"],false,CancellationToken.None);
    Until(() => advice.IsCompleted);
    var report = advice.GetAwaiter().GetResult();
    if (!report.Text.Contains("模拟商店") || !report.Text.Contains("当前理论") || report.Cards.Length==0 || report.Plan == null || report.Cards.Any(c => c.Intents.Length == 0) || original != State(sim.Slots)
        || snapshot.Units.Single(u => u.Name=="渡桥").Col != 1 || !snapshot.Units.Any(u => u.Equipment.Length > 0))
        throw new Exception(report.Text);
    Console.WriteLine(report.Text);
    Console.WriteLine(string.Join(", ",report.Cards.Select(c => $"{c.Action} {c.Weight}")));
    var cardsView = report.Render(sim);
    var demoWindow = new Window { Width = 740, SizeToContent = SizeToContent.Height, Content = cardsView,
        Background = Avalonia.Media.Brushes.White };
    cardsView.Margin = new Thickness(18);
    demoWindow.Show();
    Dispatcher.UIThread.RunJobs();
    using (var picture = demoWindow.CaptureRenderedFrame())
        picture!.Save("debug/advisor-cards.png");
    demoWindow.Close();
    sim.Board = sim.Boards.Single(b => b.Id == "simple");
    sim.Place(Card("空弦"),sim.Slots[0]);
    var simple = PlannerSnapshot.Capture(sim).Run(4,6,8,2,1,["渡桥"],false,CancellationToken.None);
    Until(() => simple.IsCompleted);
    if (!simple.GetAwaiter().GetResult().Text.Contains("仅分析阵容与经济")) throw new Exception("简易模式错误");
    Console.WriteLine("PASS planner advice");

    return;
}
AppDomain.CurrentDomain.ProcessExit += (_, _) => AlphaArkService.Stop();
var service = AlphaArkService.EnsureAsync();
if (!service.GetAwaiter().GetResult()) throw new Exception("AlphaArk 未自动就绪");
var before = State(sim.Slots);
var preview = new PlacementPreview();
preview.Attach(sim);
var win = new Window { Width = 1220, Height = 610, Content = preview };
win.Show();
T Get<T>(string name) where T : Control => preview.FindControl<T>(name)!;
void Click(string name) => Get<Button>(name).RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
string Display() => State(Get<ItemsControl>("Tiles").ItemsSource!.Cast<BoardSlot>());
if (Get<ComboBox>("Mode").SelectedIndex != 3 || Get<ComboBox>("Budget").SelectedIndex != 2) throw new Exception("默认应为深度实战优先");
Get<ComboBox>("Mode").SelectedIndex = 0;
Get<NumericUpDown>("RoundNumber").Value = 11;
Get<NumericUpDown>("Life").Value = 7;
Get<NumericUpDown>("Investor").Value = 100;
Get<NumericUpDown>("ShopLevel").Value = 6;
if (sim.Conditions != new RoundContext(11,7,6,100,0)) throw new Exception("模拟条件未同步");
Get<NumericUpDown>("RoundNumber").Value = 5;
Get<NumericUpDown>("Life").Value = 18;
Get<NumericUpDown>("Investor").Value = 0;
Get<NumericUpDown>("ShopLevel").Value = 5;
Get<CheckBox>("Summons").IsChecked = true;
IEnumerable<BoardSlot> Cells(string key) => Get<ItemsControl>(key).ItemsSource!.Cast<BoardSlot>();
void Generate(int count)
{
    Click("Run");
    Until(() => Get<Button>("Run").IsEnabled);
    if (!Get<Button>("Apply").IsEnabled) throw new Exception(Get<TextBlock>("Status").Text);
    if (Cells("Tiles").Count(s => s.Occupied) != count) throw new Exception("上场人数错误");
}
Generate(7);
if (!Cells("Tiles").Any(s => s.Operator?.Name == "渡桥") || !Cells("Tiles").Any(s => s.HasSummon))
    throw new Exception("备战上场或召唤物缺失 " + Get<TextBlock>("Status").Text);
Get<CheckBox>("Summons").IsChecked = false;
if (Get<Button>("Apply").IsEnabled) throw new Exception("旧方案仍可应用");
sim.Place(Card("夜莺"), sim.Bench[2]);
sim.Place(Card("温蒂"), sim.Bench[3]);
sim.Place(Card("伺夜"), sim.Bench[4]);
var inventory = Inventory();
Generate(8);
if (Cells("Tiles").Any(s => s.HasSummon)) throw new Exception("未关闭召唤物");
var buttons = Get<ItemsControl>("Transfers").GetVisualDescendants().OfType<Button>()
    .Where(b => b.DataContext == sim.TransferOptions[0]).ToArray();
void Adjust(string sign) => buttons.First(b => b.Content?.ToString() == sign).RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
Adjust("+");
if (sim.TransferOptions[0].Count != 1 || Get<Button>("Apply").IsEnabled)
    throw new Exception("转职数量更改未清除旧方案");
Adjust("−");
if (sim.TransferOptions[0].Count != 0) throw new Exception("转职数量减少失败");
Get<CheckBox>("Personnel").IsChecked = true;
Get<CheckBox>("Summons").IsChecked = true;
var combos = sim.TransferOptions;
if (combos.Length != sim.Equipment.Count(e => !string.IsNullOrEmpty(e.Grant)) ||
    combos.First().Heading != "主盟约" || combos.Count(t => t.HasHeading) != 2)
    throw new Exception("转职列表不完整");
combos.Single(t => t.Item.Grant == "精准").Count = 2;
combos.Single(t => t.Item.Grant == "奥术").Count = 2;
combos.Single(t => t.Item.Grant == "灵巧").Count = 1;
Generate(9);
var remaining = combos.Sum(t => t.Count);
var assigned = Cells("Tiles").Count(s => s.LeftEquipment?.Name == "变形同构体");
string Summary() => string.Join("\n", Get<ItemsControl>("StackLimit").ItemsSource!.Cast<StackLine>().Select(x => x.Label));
var summary = Summary();
if (Get<ItemsControl>("Transfers").ItemsSource!.Cast<TransferOption>().Count(t => t.Item.Grant == "维多利亚") != 1)
    throw new Exception("维式组合重复");
if (assigned == 0 || string.IsNullOrEmpty(summary) || Inventory() != inventory)
    throw new Exception("转职或上限预览异常");
var reserve = State(Cells("Reserve"));
var markers = Cells("Tiles").Where(s => s.HasSummon).Select(s => (s.Index, s.Summon)).ToArray();
if (markers.Length == 0 || Cells("Reserve").Count(s => s.Occupied) != 1) throw new Exception("备战席或召唤物错误");
Dispatcher.UIThread.RunJobs();
using var bitmap = win.CaptureRenderedFrame();
if (args.Length > 0) bitmap!.Save(args[0]);
var after = Display();
if (State(sim.Slots) != before || after == before) throw new Exception("预览状态错误");
Get<CheckBox>("Compare").IsChecked = true;
if (Display() != before || Get<Button>("Apply").IsEnabled) throw new Exception("对照失败");
Get<CheckBox>("Compare").IsChecked = false;
Click("Apply");
if (win.IsVisible || State(sim.Slots) != after || State(sim.Bench) != reserve ||
    !markers.SequenceEqual(sim.Slots.Where(s => s.HasSummon).Select(s => (s.Index, s.Summon))))
    throw new Exception("应用与预览不一致");
Until(() => !sim.ShowUpdating);
if (sim.StackSummary.Replace(" · ", "\n") != summary || combos.Sum(t => t.Count) != remaining - assigned)
    throw new Exception("叠层上限或库存与预览不一致");
foreach (var combo in combos) combo.Count = 0;
string RosterAndGear() => string.Join("|", sim.Slots.Concat(sim.Bench).Where(s => s.Occupied)
    .Select(s => $"{s.Operator!.Name},{s.Elite}," + (s.LeftEquipment?.Name == "变形同构体" ? "" : s.EquipmentLabel)).Order());
var carried = RosterAndGear();
preview = new PlacementPreview();
preview.Attach(sim);
win = new Window { Width = 1220, Height = 610, Content = preview };
win.Show();
Get<ComboBox>("Mode").SelectedIndex = 0;
if (sim.VisibleTransfers.Sum(t => t.Total) != assigned) throw new Exception("未计入已穿戴转职");
buttons = Get<ItemsControl>("Transfers").GetVisualDescendants().OfType<Button>()
    .Where(b => b.DataContext is TransferOption row && row == sim.VisibleTransfers.First(t => t.Total > 0)).ToArray();
Adjust("+");
Generate(8);
if (!Get<TextBlock>("Stock").Text!.EndsWith($"/ {assigned + 1} 组")) throw new Exception("重复计算穿戴库存");
Adjust("−");
Generate(8);
Click("Apply");
if (RosterAndGear() != carried || combos.Sum(t => t.Count) +
    sim.Slots.Count(s => s.LeftEquipment?.Name == "变形同构体") != assigned || sim.Slots.Count(s => s.Occupied) != 8 ||
    sim.Bench.Count(s => s.Occupied) != 2 || sim.Slots.Any(s => s.HasSummon))
    throw new Exception("从九人切换回八人时未正确回收干员或清理召唤物");
Until(() => !sim.ShowUpdating);
foreach (var combo in combos) combo.Count = 0;
Console.WriteLine($"站位预览、原图对照与应用通过。{sim.StackSummary}");
sim.Clear();
foreach (var p in new (string Name, int R, int C, bool Elite, string Dir)[] {
    ("空弦",1,4,false,"down"), ("阿米娅",1,5,true,"down"), ("霍尔海雅",2,4,false,"right"),
    ("佩佩",2,5,true,"right"), ("华法琳",3,4,true,"up"), ("薇薇安娜",4,3,false,"down"),
    ("凛御银灰",4,4,true,"left"), ("Mon3tr",4,7,true,"right") })
{
    var slot = sim.Slots.Single(s => s.Row == p.R && s.Col == p.C);
    sim.Place(Card(p.Name), slot);
    if (p.Elite) sim.ToggleElite(slot);
    sim.Face(slot, p.Dir);
}
sim.Place(Card("渡桥"), sim.Bench[1]);
Until(() => !sim.ShowUpdating);
Console.WriteLine(sim.StackSummary);
preview = new PlacementPreview();
preview.Attach(sim);
win = new Window { Width = 1220, Height = 650, Content = preview };
win.Show();
Get<ComboBox>("Mode").SelectedIndex = 1;
Get<ComboBox>("Budget").SelectedIndex = 2;
Get<CheckBox>("LockTeam").IsChecked = true;
Generate(8);
Console.WriteLine(Get<TextBlock>("Status").Text);
Console.WriteLine(Summary());
if (Summary().Contains("→") || !Get<TextBlock>("Status").Text!.Contains("合计 459")) throw new Exception("极限站位不符");
if (!Get<ItemsControl>("StackLimit").ItemsSource!.Cast<StackLine>().Any(s => s.Hint.Contains("→")))
    throw new Exception("叠层明细缺失");
var bonds = Get<ItemsControl>("Bonds").ItemsSource!.Cast<BondProgress>().ToArray();
if (!bonds.SequenceEqual(bonds.OrderByDescending(b => b.Active).ThenByDescending(b => b.Kind == "主盟约")))
    throw new Exception("盟约排序错误");
Dispatcher.UIThread.RunJobs();
using var stacked = win.CaptureRenderedFrame();
if (args.Length > 0) stacked!.Save(Path.Combine(Path.GetDirectoryName(args[0])!, "stack-proof.png"));
var solution = Display();
Click("Apply");
Until(() => !sim.ShowUpdating);
if (State(sim.Slots) != solution) throw new Exception("叠层应用不符");
var mainWindow = new MainWindow(sim, false);
mainWindow.Show();
Dispatcher.UIThread.RunJobs();
using var mainFrame = mainWindow.CaptureRenderedFrame();
if (args.Length > 0) mainFrame!.Save(Path.Combine(Path.GetDirectoryName(args[0])!, "board-107.png"));
var tiles = mainWindow.GetVisualDescendants().OfType<Button>().ToArray();
var transfer = tiles.First(b => b.DataContext is TransferOption);
var occupied = tiles.First(b => b.DataContext is BoardSlot { Occupied: true, Bench: false } && b.Classes.Contains("slot"));
Point Center(Button button) => button.TranslatePoint(new Point(button.Bounds.Width/2, button.Bounds.Height/2), mainWindow)!.Value;
mainWindow.MouseDown(Center(transfer), MouseButton.Left);
mainWindow.MouseMove(Center(occupied), RawInputModifiers.LeftMouseButton);
mainWindow.MouseUp(Center(occupied), MouseButton.Left);
var recipient = (BoardSlot)occupied.DataContext!;
if (recipient.RightEquipment?.Grant != ((TransferOption)transfer.DataContext!).Item.Grant)
    throw new Exception("转职拖放失败");
sim.Unequip(recipient);
var pool = tiles.First(b => b.Classes.Contains("operator"));
var emptyBench = tiles.First(b => b.Classes.Contains("slot") && b.DataContext is BoardSlot { Bench:true, Occupied:false });
var near = Center(emptyBench) - new Vector(0, emptyBench.Bounds.Height/2 + 8);
mainWindow.MouseDown(Center(pool), MouseButton.Left);
mainWindow.MouseMove(near, RawInputModifiers.LeftMouseButton);
mainWindow.MouseUp(near, MouseButton.Left);
if (((BoardSlot)emptyBench.DataContext!).Operator != pool.DataContext) throw new Exception("备战区吸附失败");
sim.Remove((BoardSlot)emptyBench.DataContext!);
mainWindow.Hide();
var pinned = sim.Slots.First(s => s.Occupied);
var owner = pinned.Operator;
sim.Equip(sim.Equipment.Single(e => e.Name == "变形同构体"), pinned);
sim.Equip(sim.Equipment.Single(e => e.Name == "精准狙击镜"), pinned);
Until(() => !sim.ShowUpdating);
preview = new PlacementPreview();
preview.Attach(sim);
win = new Window { Width = 1220, Height = 650, Content = preview };
win.Show();
Get<ComboBox>("Mode").SelectedIndex = 1;
Get<ComboBox>("Budget").SelectedIndex = 0;
Get<ComboBox>("TargetBond").SelectedItem = "精准";
Get<ComboBox>("Priority").SelectedItem = "远见优先";
Get<CheckBox>("LockTeam").IsChecked = true;
Get<CheckBox>("PinUnit").IsChecked = true;
if (Get<CheckBox>("Reassign").IsChecked != true || sim.VisibleTransfers.Sum(t => t.Total) != 1)
    throw new Exception("重分配默认值或库存错误");
Generate(8);
Console.WriteLine(Get<TextBlock>("Status").Text);
if (!Get<TextBlock>("Status").Text!.Contains("精准") || !Get<TextBlock>("Status").Text!.Contains("远见优先"))
    throw new Exception("目标错误");
Click("Apply");
Until(() => !sim.ShowUpdating);
if (pinned.Operator != owner || combos.Sum(t => t.Count) +
    sim.Slots.Count(s => s.LeftEquipment?.Name == "变形同构体") != 1) throw new Exception("锁定或重分配失败");
sim.Clear();
var anchor = sim.Slots.Single(s => s.Row == 2 && s.Col == 4);
sim.Place(Card("空弦"), anchor);
sim.Place(Card("渡桥"), sim.Bench[3]);
sim.ToggleElite(sim.Bench[3]);
mainWindow.Show();
Dispatcher.UIThread.RunJobs();
var boardScroll = mainWindow.FindControl<ScrollViewer>("BoardScroll")!;
var boardBounds = boardScroll.Bounds;
if (!sim.SaveTemplate("预留备战席")) throw new Exception("模板保存失败");
Dispatcher.UIThread.RunJobs();
if (boardScroll.Bounds != boardBounds || boardBounds.Height <= 0)
    throw new Exception("模板保存改变了棋盘尺寸");
mainWindow.Hide();
sim.Clear();
sim.LoadSavedLineups();
sim.SelectTemplate(sim.SavedLineups.Single(x => x.Name == "预留备战席"));
if (sim.Bench[3].GhostOperator?.Name != "渡桥") throw new Exception("备战席预览缺失");
sim.CancelMapTemplatePlacement();
if (sim.Bench.Any(s => s.Occupied || s.HasGhost)) throw new Exception("取消模板后仍有残留");
sim.SelectTemplate(sim.SavedLineups.Single(x => x.Name == "预留备战席"));
sim.RotateMapTemplate();
sim.PlaceMapTemplate(anchor);
if (sim.Bench[3].Operator?.Name != "渡桥" || !sim.Bench[3].Elite || anchor.Operator?.Name != "空弦")
    throw new Exception("模板还原异常");
sim.StartMapTemplatePlacement();
sim.PlaceMapTemplate(anchor);
if (sim.Bench[0].Operator?.Name != "渡桥" || sim.Bench[1].Operator?.Name != "空弦")
    throw new Exception("备战席预留顺序异常");
foreach (var slot in sim.Bench.Where(s => s.Empty)) sim.Place(Card("空弦"), slot);
var full = Inventory();
sim.StartMapTemplatePlacement();
sim.PlaceMapTemplate(anchor);
if (Inventory() != full || !sim.IsPlacingMapTemplate) throw new Exception("容量不足必须整体取消");
sim.CancelMapTemplatePlacement();
Until(() => !sim.ShowUpdating);
Console.WriteLine("模板保存、备战席预留和容量校验通过。");
sim.Clear();
sim.Board = sim.Boards.Single(b => b.Id == "act3autochess_m09");
var names = "塞雷娅 风絮 仇白 华法琳 阿米娅 Mon3tr 余 可露希尔 铃兰 锡人 老鲤".Split(' ');
var positions = new[] { (1,4),(1,5),(1,6),(1,7),(2,6),(2,7),(3,7),(4,3) };
for (int i = 0; i < names.Length; i++)
{
    var cell = i >= 8 ? sim.Bench[i-8] : sim.Slots.Single(s => (s.Row,s.Col) == positions[i]);
    sim.Place(Card(names[i]), cell);
    sim.ToggleElite(cell);
    if (i < 8) sim.Face(cell, i == 3 ? "left" : i == 4 ? "up" : "right");
}
Until(() => !sim.ShowUpdating);
if (sim.LastEvaluation.Totals.Values.Sum() != 273) throw new Exception(sim.StackSummary);
preview = new PlacementPreview();
preview.Attach(sim);
win = new Window { Width = 1220, Height = 710, Content = preview };
win.Show();
Get<ComboBox>("Mode").SelectedIndex = 1;
if (Get<WrapPanel>("ModelBar").IsVisible) throw new Exception("离线叠层不应展示模型参数");
Get<NumericUpDown>("Investor").Value = 99;
Generate(8);
if (!Get<TextBlock>("Status").Text!.Contains("合计 289")) throw new Exception(Get<TextBlock>("Status").Text);
Get<ComboBox>("Priority").SelectedItem = "投资人优先";
Get<ComboBox>("TargetBond").SelectedItem = "投资人";
Get<NumericUpDown>("Investor").Value = 100;
if (Get<ComboBox>("Priority").SelectedIndex != 0 || Get<ComboBox>("TargetBond").SelectedIndex != 0)
    throw new Exception("满层后投资人仍为目标");
if (Get<Button>("Apply").IsEnabled) throw new Exception("修改层数后未清除旧站位");
Generate(8);
if (!Get<TextBlock>("Status").Text!.Contains("合计 313")) throw new Exception(Get<TextBlock>("Status").Text);
Dispatcher.UIThread.RunJobs();
using var suzuFrame = win.CaptureRenderedFrame();
if (args.Length > 0) suzuFrame!.Save(Path.Combine(Path.GetDirectoryName(args[0])!, "suzuran-108.png"));
Click("Apply");
Until(() => !sim.ShowUpdating);
if (sim.LastEvaluation.Totals.Values.Sum() != 313 || !sim.StackDetails.Contains("铃兰→仇白"))
    throw new Exception(sim.StackDetails);
Console.WriteLine("隐匿图 273 → 289 → 313，铃兰复触与应用后复核通过");
sim.Clear();
sim.Board = sim.Boards.Single(b => b.Id == "act3autochess_m11");
var trio = new[] { "仇白", "铃兰", "华法琳" };
for (int i = 0; i < trio.Length; i++)
{
    var slot = sim.Slots.Single(s => s.Row == 1 && s.Col == i + 3);
    sim.Place(Card(trio[i]), slot);
    sim.ToggleElite(slot);
}
Until(() => !sim.ShowUpdating);
preview = new PlacementPreview();
preview.Attach(sim);
win = new Window { Width = 1220, Height = 710, Content = preview };
win.Show();
Get<NumericUpDown>("Investor").Value = 0;
Get<ComboBox>("Budget").SelectedIndex = 0;
Get<CheckBox>("LockTeam").IsChecked = true;
Generate(3);
var localPlan = Display();
Get<CheckBox>("CompareModel").IsChecked = true;
Generate(3);
if (Display() != localPlan || !System.Text.RegularExpressions.Regex.IsMatch(Get<TextBlock>("Status").Text!, "模型复选 [1-5] 组"))
    throw new Exception(Get<TextBlock>("Status").Text);
if (Get<Button>("SwitchPlan").IsVisible)
{
    Click("SwitchPlan");
    var other = Display();
    Click("SwitchPlan");
    if (Display() != localPlan || other == localPlan) throw new Exception("切换站位异常");
    Click("SwitchPlan");
}
Dispatcher.UIThread.RunJobs();
using var comparison = win.CaptureRenderedFrame();
if (args.Length > 0) comparison!.Save(Path.Combine(Path.GetDirectoryName(args[0])!, "compare-109.png"));
var applied = Display();
Click("Apply");
Until(() => !sim.ShowUpdating);
if (State(sim.Slots) != applied) throw new Exception("复选站位未正确应用");
Console.WriteLine("模型复选与应用通过");
mainWindow.Close();
