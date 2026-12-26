using Avalonia.Controls;
using Avalonia.Interactivity;
using Avalonia.Threading;

namespace StrongholdAssistant.Desktop;

internal static class ReverseSteps
{
    internal const string Name = "诗怀雅";
    internal const string Coin = "盟约之币";
    internal static int Coins(CurrentRoster roster) => roster.Loose?.Count(s => s == Coin) ?? 0;
    internal const int Goal = 50;
    internal static bool Eligible(string op, CurrentPiece unit) => op switch
    {
        "equip" => unit.Elite != null && unit.Equipment.Length < 2,
        "sell" => unit.Name == Name,
        _ => false
    };

    internal static LiveShop RequireEconomy(CurrentRoster roster, LiveBond[] bonds)
    {
        if (roster.Shop is not { Level: 6 } shop) throw new InvalidOperationException("需要六本商店");
        if (!bonds.Any(b => b is { Name: "投资人", Active: true, Stacks: >= 100 }) ||
            !bonds.Any(b => b is { Name: "奇迹", Active: true, Stacks: >= 325 }))
            throw new InvalidOperationException("需要已激活的投资人 ≥ 100 层、奇迹 ≥ 325 层");
        return shop;
    }

    internal static string? Next(CurrentRoster roster, LiveBond[] bonds)
    {
        var shop = RequireEconomy(roster, bonds);
        if (shop.Rewards != null) throw new InvalidOperationException("请先领取奖励");
        bool pendingCoins = Coins(roster) > 0;
        if (pendingCoins && roster.Units.Any(u => Eligible("equip", u))) return "equip";
        if (roster.Units.Any(u => u.Name == Name)) return "sell";
        if (!pendingCoins && shop.Gold >= Goal) return null;
        if (shop.Gold < 3) throw new InvalidOperationException("金币不足 3，无法购买诗怀雅");
        if (roster.Units.Count(u => u.Row < 0) >= 10) throw new InvalidOperationException("备战区已满");
        if (shop.Offers.Any(o => !o.Item && o.Name == Name)) return "buy";
        if (shop.Offers.Any(o => o.Name == "待确认")) throw new InvalidOperationException("商店仍有未识别商品");
        return "refresh";
    }

    internal static int Slot(string op, CurrentRoster roster)
    {
        if (roster.Shop is not { Level: 6 } shop) throw new InvalidOperationException("请先达到六本");
        if (op == "refresh") return 0;
        if (op == "buy")
        {
            if (roster.Units.Count(u => u.Row < 0) >= 10) throw new InvalidOperationException("备战区已满");
            var offer = shop.Offers.FirstOrDefault(o => !o.Item && o.Name == Name && o.Slot is >= 1 and <= 6)
                ?? throw new InvalidOperationException("商店中没有诗怀雅");
            if (offer.Price > shop.Gold) throw new InvalidOperationException("金币不足");
            return offer.Slot;
        }
        if (op is not ("equip" or "sell")) throw new InvalidOperationException("未知操作");
        if (op == "equip" && Coins(roster) == 0) throw new InvalidOperationException("未同步到未穿戴的盟约之币");
        var unit = roster.Units.Where(u => Eligible(op, u)).OrderBy(u => u.Row >= 0)
            .ThenBy(u => u.Equipment.Length).FirstOrDefault()
            ?? throw new InvalidOperationException(op == "sell" ? "未持有诗怀雅" : "没有可用装备栏");
        return unit.Col;
    }

    // 只确认购买、装备和出售；刷新不依赖商店内容变化，不在此校验。
    internal static bool Confirmed(string op, CurrentRoster before, CurrentRoster after)
    {
        if (before.Session != after.Session || before.Round != after.Round ||
            before.Shop is not { } old || after.Shop is not { } shop) return false;
        return op switch
        {
            "buy" => old.Offers.FirstOrDefault(o => !o.Item && o.Name == Name) is { } purchased &&
                shop.Gold < old.Gold && !shop.Offers.Any(o => o.Slot == purchased.Slot && o.Name == Name),
            "equip" => Coins(after) < Coins(before) && shop.Gold > old.Gold,
            "sell" => after.Units.Count(u => u.Name == Name) < before.Units.Count(u => u.Name == Name) && shop.Gold > old.Gold,
            _ => false
        };
    }
}

public sealed partial class MainWindow
{

    private bool restartingElevated;
    private void RestartReverseElevated(object? sender, RoutedEventArgs e)
    {
        if (!ReverseActions.IsEnabled || restartingElevated) return;
        try
        {
            using var next = System.Diagnostics.Process.Start(ReversePermissions.RestartInfo())
                ?? throw new InvalidOperationException("未能启动管理员实例");
            restartingElevated = true;
            Close();
        }
        catch (System.ComponentModel.Win32Exception error) when (error.NativeErrorCode == 1223)
        {
            RecordReverse("已取消管理员授权，当前助手继续运行。");
        }
        catch (Exception error) { RecordReverse($"重启失败 · {error.Message}"); }
    }

    private LiveBans? ReverseBans(MatchProgress progress) =>
        progress.Bans ?? (OpeningPage.SelectedBonds is { Length: > 0 } selected ? new(selected, null) : null);

    private HashSet<string> SelectedBonds() => ReverseChecks.Children.OfType<CheckBox>()
        .Where(b => b.IsChecked == true).Select(b => (string)b.Content!).ToHashSet();

    private TerminalGoal[] TerminalGoals(string? mapId) => CatchTerminal.IsChecked != true ? [] :
        _simulator.Slots.Concat(_simulator.Bench).Where(s => s.Unit != null)
            .Select(s => new TerminalGoal(s.Unit!.Operator.Name,
                !s.Bench && _simulator.Board.Id == mapId ? s.Index : -1)).ToArray();

    private OperatorData[] ReverseCandidates(MatchProgress progress) =>
        ReverseCycle.Candidates(_simulator.Catalog?.Operators ?? [], progress.Bonds, ReverseBans(progress), SelectedBonds(), CatchGreyy.IsChecked == true);

    private ReverseGeometry CurrentGeometry() => new ReverseGeometry(ReverseScale.SelectedIndex switch { 0 => .9, 1 => 1, _ => SettingsPage.ShopScale / 100d },
        ReverseScale.SelectedIndex == 2 ? SettingsPage.ShopOffsetX : 0,
        ReverseScale.SelectedIndex == 2 ? SettingsPage.ShopOffsetY : 0,
        ReverseBench.SelectedIndex == 0, ReverseGear.SelectedIndex,
        ReverseField.SelectedIndex switch { 1 => 3.5, 2 => 5, 3 => 5.5, _ => 3 },
        ReverseHalf.IsChecked == true ? 5.5 : 5);

    private void BindReverse()
    {
        foreach (var name in ReverseCycle.TargetBonds)
            ReverseChecks.Children.Add(new CheckBox { Content = name, IsChecked = true });
        var timer = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(400) };
        long nextCheck = 0;
        void ShowSpeed()
        {
            CoinSpeedLabel.Text = $"{CoinSpeed.Value:0.0}×";
            CycleSpeedLabel.Text = $"{CycleSpeed.Value:0.0}×";
            CycleIntervals.Text = $"刷新 {IntervalMs(350)} · 动作 {IntervalMs(420)} ms";
        }
        CoinSpeed.ValueChanged += (_, _) => ShowSpeed();
        CycleSpeed.ValueChanged += (_, _) => ShowSpeed();
        ShowSpeed();
        void ShowSale() => SaleStatus.Text = SaleSettings().Status;
        EnableAfa.IsCheckedChanged += (_, _) => ShowSale();
        AfaKey.TextChanged += (_, _) => ShowSale();
        ShowSale();
        OperatorCard[] portraits = [];
        void CheckAll(bool value)
        {
            foreach (var box in ReverseChecks.Children.OfType<CheckBox>()) box.IsChecked = value;
            Update();
        }
        SelectAllBonds.Click += (_, _) => CheckAll(true);
        ClearBonds.Click += (_, _) => CheckAll(false);
        void Update()
        {
            if (Environment.TickCount64 >= nextCheck)
            {
                nextCheck = Environment.TickCount64 + 2000;
                var games = ReverseInput.GameWindows();
                var access = ReversePermissions.Read(_capture.WorkerId, games.Count == 1 ? games.Single() : 0);
                ReverseAccess.Text = access.Status;
                ReverseElevate.IsVisible = access.CanRestart;
            }
            ReverseLayout.IsVisible = ReverseMode.SelectedIndex == 0;
            ReverseLayout.Header = $"网络坐标　·　{(ReverseScale.SelectedIndex switch { 0 => 90, 1 => 100, _ => SettingsPage.ShopScale })}%　·　备战{(ReverseBench.SelectedIndex == 0 ? "右" : "左")}起　·　装备{(ReverseGear.SelectedIndex is 0 or 2 ? "右" : "左")}起";
            var monitor = ScenePage.Monitor;
            var progress = monitor.Progress;
            var selected = SelectedBonds();
            TargetSummary.Text = $"倒转盟约　{selected.Count} / {ReverseCycle.TargetBonds.Length}";
            var plan = TerminalGoals(progress.MapId);
            TerminalStatus.Text = plan.Length == 0 ? "请先在小队规划器放入目标干员" :
                $"小队规划器 · {plan.Length} 名精锐目标，等待同步";
            var pool = ReverseCandidates(progress);
            if (selected.Contains("炎") && !plan.Any(g => g.Name == ReverseSteps.Name) &&
                _simulator.Catalog?.Operators.FirstOrDefault(o => o.Name == ReverseSteps.Name) is { } swire &&
                !pool.Contains(swire)) pool = [swire, ..pool];
            ReversePoolTitle.Text = $"倒转候选 · {pool.Length} 名　{(ReverseBans(progress) == null ? "未同步禁用" : "已过滤禁用")} · 已按目标盟约筛选";
            var cards = pool.Select(o => _simulator.FindOperator(o.Id)).OfType<OperatorCard>().ToArray();
            if (!cards.SequenceEqual(portraits)) ReversePool.ItemsSource = portraits = cards;
            if (monitor.PreparationSnapshot() is not { } data)
            {
                ReverseGridPreview.Text = "等待休整期同步";
                ReverseLive.Text = ScenePage.Listening ? monitor.Status : "监听未开启 · 请先到「局内辅助」启动进程";
                return;
            }
            if (ReverseLayout.IsExpanded) ReverseGridPreview.Text = CurrentGeometry().Preview(data.Roster);
            if (plan.Length > 0)
            {
                var missing = ReverseCycle.Missing(plan, data.Roster).Where(p => p.Value > 0).ToArray();
                var detail = string.Join("　", missing.Select(p => $"{p.Key} ×{p.Value}"));
                TerminalStatus.Text = $"全精锐 · 还需 {missing.Sum(p => p.Value)} 张　{detail}" +
                    (progress.MapId == null ? "　地图未同步，暂留备战区" :
                    data.Roster.Units.Count(u => u.Row >= 0) is 0 or >= 8 ? "　暂无可确认的上场位，暂留备战区" : "");
            }
            var layers = string.Join("　", data.Progress.Bonds.Where(b => b.Stacks > 100).OrderByDescending(b => b.Stacks)
                .Select(b => $"{b.Name} {b.Stacks}{(b.Active ? "" : "（未激活）")}"));
            var position = $"{ReverseCycle.Copies(data.Roster)}　逻各斯 {ReverseCycle.Copies(data.Roster, "逻各斯")}　黍 {ReverseCycle.Copies(data.Roster, "黍")}　格雷伊 {ReverseCycle.Copies(data.Roster, ReverseCycle.Greyy)}　空位 {10 - data.Roster.Units.Count(u => u.Row < 0)}";
            var slots = string.Join("、", data.Shop.Offers.Where(o => o.Name == ReverseSteps.Name).Select(o => o.Slot));
            ReverseLive.Text = $"{data.Roster.Turn}　{data.Shop.Level} 本　{data.Shop.Gold} 金　{layers}\n" +
                $"诗怀雅 · {position}　商店 · {(slots.Length == 0 ? "未出现" : "右起 " + slots)}　盟约之币 · {ReverseSteps.Coins(data.Roster)} 枚";
        }
        timer.Tick += (_, _) => Update();
        ReverseLive.AttachedToVisualTree += (_, _) => { Update(); timer.Start(); };
        ReverseLive.DetachedFromVisualTree += (_, _) => timer.Stop();
    }

    private CancellationTokenSource? reverseRun;
    // Only scale pacing. Gesture timing, cancellation and receipt timeouts are independent.
    private int IntervalMs(int baseline) => Math.Max(17, (int)Math.Round(baseline / CycleSpeed.Value));

    private ReverseAfa SaleSettings() => ReverseAfa.Read(EnableAfa.IsChecked == true, AfaKey.Text);

    private void RecordReverse(string text) => AppendLog("电表倒转", text);

    private async void ReverseStep(object? sender, RoutedEventArgs e)
    {
        if (sender is not Button { Tag: string mode }) return;
        if (reverseRun != null)
        {
            if (mode is "auto" or "loop") reverseRun.Cancel();
            return;
        }
        var saleSettings = SaleSettings();
        if (mode is "auto" or "loop" or "sell" && !saleSettings.Valid)
        {
            RecordReverse(saleSettings.Status);
            AfaKey.Focus();
            return;
        }
        var selected = SelectedBonds();
        var goals = TerminalGoals(ScenePage.Monitor.Progress.MapId);
        if (mode == "loop" && CatchTerminal.IsChecked == true && goals.Length == 0)
        {
            RecordReverse("小队规划器为空，请先设置终端阵容");
            return;
        }
        if (mode == "loop" && selected.Count == 0 && goals.Length == 0)
        {
            RecordReverse("请至少勾选一个倒转盟约");
            return;
        }
        var cycle = mode == "loop" ? new ReverseCycle(selected, CatchMimic.IsChecked == true, goals) : null;
        bool auto = mode == "auto" || cycle != null;
        using var run = new CancellationTokenSource();
        reverseRun = run;
        AfaOptions.IsEnabled = ReverseMode.IsEnabled = ReverseLayout.IsEnabled = ReverseTargets.IsEnabled = ReverseActions.IsEnabled = ReverseElevate.IsEnabled = ReverseMethod.IsEnabled = false;
        ReverseLoop.IsEnabled = cycle != null;
        ReverseAuto.IsEnabled = mode == "auto";
        if (cycle != null) ReverseLoop.Content = "停止倒转  ·  Esc";
        if (mode == "auto") ReverseAuto.Content = "停止赚钱  ·  Esc";
        var monitor = ScenePage.Monitor;
        var cancel = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(40) };
        cancel.Tick += (_, _) =>
        {
            if (_closed || ReverseInput.EscapeHeld || WorkspaceTabs.SelectedItem != ToolsTab) run.Cancel();
        };
        cancel.Start();
        try
        {
            string method = ReverseMethod.SelectedIndex == 1 ? "PostMessageWithCursorPos" : "Seize";
            bool direct = ReverseMode.SelectedIndex == 0;
            var layout = CurrentGeometry();
            nint game = 0;
            int steps = 0;
            if (cycle != null)
            {
                if (!ScenePage.Listening) throw new InvalidOperationException("请先启动局内监听");
                game = await ReverseInput.FocusAsync();
                var first = direct ? ReverseInput.Calculate(game, layout, new(0, 0, []), "refresh", 0, null) :
                    await _capture.LocateReverseAsync(game, "refresh", 0, method, new(0, 0, []), reuse: true).WaitAsync(run.Token);
                run.Token.ThrowIfCancellationRequested();
                if (ReverseInput.EscapeHeld || !ReverseInput.Foreground(game)) throw new OperationCanceledException();
                if (direct) await _capture.ExecuteDirectAsync(game, "refresh", method, first);
                else await _capture.ExecuteReverseAsync(first.Ticket);
                RecordReverse(direct ? "网络极速 · 读取局内数据" : "图像兼容 · 读取局内数据");
                await Task.Delay(IntervalMs(350), run.Token);
                for (int i = 0; i < 35 && monitor.PreparationSnapshot() == null; i++)
                    await Task.Delay(100, run.Token);
            }
            var initial = monitor.PreparationSnapshot() ??
                throw new InvalidOperationException("等待六本休整期商店同步 · " + monitor.Status);
            bool recorded = false, deferred = false;
            int missing = 0, retries = 0;
            CurrentRoster? retryCoin = null;
            do
            {
                run.Token.ThrowIfCancellationRequested();
                var data = monitor.PreparationSnapshot() ?? throw new InvalidOperationException("已离开休整期或同步中断");
                var before = data.Roster;
                if (before.Session != initial.Roster.Session || before.Round != initial.Roster.Round)
                    throw new InvalidOperationException("对局或回合已切换");
                if (retryCoin != null && !retryCoin.SameAdvice(before))
                {
                    if (!auto) break;
                    retryCoin = null;
                    retries = 0;
                }
                if (cycle != null && goals.Length > 0)
                    cycle.Map = _simulator.Catalog?.Maps.FirstOrDefault(m => m.Id == data.Progress.MapId);
                var move = cycle?.Next(before, data.Progress.Bonds, ReverseCandidates(data.Progress), _simulator.Catalog?.Operators, ReverseBans(data.Progress));
                if (auto && !deferred && ReverseSteps.Coins(before) > 0 &&
                    !before.Units.Any(u => ReverseSteps.Eligible("equip", u)))
                {
                    deferred = true;
                    RecordReverse("装备栏已满 · 先找诗怀雅，获得空栏后再用币");
                }
                if (cycle is { Initialized: true } && !recorded)
                {
                    RecordReverse($"开局清理完成 · 开始按目标盟约选牌 · {data.Shop.Gold} 金");
                    recorded = true;
                }
                var op = move?.Op ?? (auto ? ReverseSteps.Next(before, data.Progress.Bonds) : mode);
                if (op is null or "done")
                {
                    RecordReverse($"已完成 · {data.Shop.Gold} 金 · 共 {steps} 步");
                    break;
                }
                int slot = move?.Slot ?? ReverseSteps.Slot(op, before);
                var name = move?.Name ?? ReverseSteps.Name;
                string label = op switch { "deploy" => "上场" + name, "buy" => "购买" + name, "reward" => "领取奖励 · " + name,
                    "give" => $"{move!.Gear} → {name}", "discard" => "销毁" + name, "equip" => "消耗盟约之币", "sell" => "售出" + name, _ => "刷新" };
                if (move is { Op: "give", Gear: ReverseCycle.Mimic }) label = $"拟态三合一 · {name}";
                if (move?.Receiver == true) label = "购买身份牌目标 · " + name;
                if (move?.Gear == ReverseCycle.Badge && _simulator.Catalog?.Operators.FirstOrDefault(o => o.Name == name) is { } recipient)
                    label += " · " + string.Join("、", data.Progress.Bonds.Where(b => b.Stacks < 999 && (selected == null || selected.Contains(b.Name)) && recipient.Bonds.Contains(b.Name))
                        .Select(b => $"{b.Name} {b.Stacks}"));
                if (game == 0)
                {
                    RecordReverse($"{(direct ? "Win32" : "Maa")} · {method} · 正在定位游戏");
                    game = await ReverseInput.FocusAsync();
                }
                if (!ReverseInput.Foreground(game)) throw new InvalidOperationException("游戏失去焦点");
                run.Token.ThrowIfCancellationRequested();
                // The reward panel accepts input slightly later than its network notification.
                if (direct && op == "reward") await Task.Delay(180, run.Token);
                ReverseGesture gesture;
                try
                {
                    gesture = direct ? ReverseInput.Calculate(game, layout, before, op, slot, move) :
                        await _capture.LocateReverseAsync(game, op, slot, method, before, move?.Sale, move?.Discard, move?.Item, move?.Target, reuse: auto, row: move?.Row ?? -1, col: move?.Col ?? -1).WaitAsync(run.Token);
                    missing = 0;
                }
                catch (InvalidOperationException ex) when (op is "equip" or "discard" or "give" &&
                    (ex.Message.Contains("盟约之币尚未同步槽位") || ex.Message.Contains("未定位待销毁装备") || ex.Message.Contains("未定位待分配装备")))
                {
                    // Nothing has been sent yet. Re-read both sources after the equipment row settles.
                    var placed = before.LoosePositions?.Count(p => p.Name == ReverseSteps.Coin) ?? 0;
                    if (missing++ == 0) RecordReverse(op == "give" ? $"{label} · 等待装备区更新" :
                        $"{label} · 等待装备区更新 · 盟约之币共 {ReverseSteps.Coins(before)} 枚，已定位槽位 {placed} 个");
                    if (missing <= 4)
                    {
                        await Task.Delay(100, run.Token);
                        continue;
                    }
                    if (cycle == null || op != "equip") throw;
                    missing = 0;
                    cycle.WaitForCoins(before);
                    RecordReverse("未同步到钱币槽位 · 先完成待售操作，再刷新同步");
                    continue;
                }
                var access = ReversePermissions.Read(_capture.WorkerId, game);
                if (steps == 0) RecordReverse(access.Status);
                if (access.Mismatch) throw new InvalidOperationException("游戏权限更高，请使用相同权限后重试");
                var target = string.Join(",", gesture.Start);
                if (gesture.End != null) target += " → " + string.Join(",", gesture.End);
                if (gesture.BenchColumn is int col) target += $" · 左起第 {col+1} 格";
                if (!auto) RecordReverse($"{label} · {gesture.Width}×{gesture.Height} · {gesture.Scale:P0} · {target}");
                run.Token.ThrowIfCancellationRequested();
                var live = monitor.PreparationSnapshot();
                if (_closed || ReverseInput.EscapeHeld || !ReverseInput.Foreground(game) || live == null)
                    throw new InvalidOperationException("已取消，窗口或局内状态已变化");
                if (!before.SameAdvice(live.Value.Roster) ||
                    cycle != null && cycle.Next(live.Value.Roster, live.Value.Progress.Bonds, ReverseCandidates(live.Value.Progress), _simulator.Catalog?.Operators, ReverseBans(live.Value.Progress)) != move ||
                    cycle == null && auto && ReverseSteps.Next(live.Value.Roster, live.Value.Progress.Bonds) != op)
                {
                    // 自动模式还没发送这次输入，按刚同步到的新快照重新决策即可。
                    if (auto) continue;
                    throw new InvalidOperationException("已取消，窗口或局内状态已变化");
                }
                var afa = op is "sell" or "discard" ? saleSettings : null;
                if (afa != null) label += $" · {afa.Status}";
                double speed = retries > 0 ? Math.Min(CoinSpeed.Value, 1.5) : CoinSpeed.Value;
                if (direct) await _capture.ExecuteDirectAsync(game, op, method, gesture, speed, afa?.Keys);
                else await _capture.ExecuteReverseAsync(gesture.Ticket, speed, afa?.Keys);
                if (op == "refresh")
                {
                    steps++;
                    cycle?.Refreshed();
                    AppendLog("倒转刷新", $"刷新已执行 · 金币 {data.Shop.Gold} · 盟约之币 {ReverseSteps.Coins(before)}");
                    if (!auto) break;
                    await Task.Delay(IntervalMs(350), run.Token);
                    continue;
                }
                CurrentRoster? confirmed = null;
                long sent = Environment.TickCount64;
                var purchase = op is "buy" or "reward" ? new ReversePurchase(before, op, slot, name, sent) : null;
                bool retry = false;
                while (Environment.TickCount64 < (purchase?.Deadline ?? sent + 2500))
                {
                    await Task.Delay(purchase == null ? IntervalMs(100) : Math.Min(20, IntervalMs(100)), run.Token);
                    if (monitor.PreparationSnapshot()?.Roster is not { } after)
                    {
                        purchase?.Due(null, Environment.TickCount64);
                        continue;
                    }
                    if (after.Round != before.Round || after.Session != before.Session)
                        throw new InvalidOperationException("回合或对局已变化");
                    if (cycle?.Accept(move!, before, after) ?? ReverseSteps.Confirmed(op, before, after))
                    {
                        confirmed = after;
                        break;
                    }
                    if (purchase != null)
                    {
                        int clicks = purchase.Due(after, Environment.TickCount64);
                        if (clicks == 0) continue;
                        // Maa tickets are one-use. Network mode keeps the exact client coordinates.
                        var repeat = direct ? gesture :
                            await _capture.LocateReverseAsync(game, op, slot, method, before, reuse: auto).WaitAsync(run.Token);
                        run.Token.ThrowIfCancellationRequested();
                        if (_closed || ReverseInput.EscapeHeld || !ReverseInput.Foreground(game) ||
                            repeat.Width != gesture.Width || repeat.Height != gesture.Height ||
                            !repeat.Start.SequenceEqual(gesture.Start)) throw new OperationCanceledException();
                        if (purchase.Due(monitor.PreparationSnapshot()?.Roster, Environment.TickCount64) != clicks)
                            continue;
                        if (direct) await _capture.ExecuteDirectAsync(game, op, method, repeat, singleClick: clicks == 1);
                        else await _capture.ExecuteReverseAsync(repeat.Ticket, singleClick: clicks == 1);
                        purchase.Sent(Environment.TickCount64);
                        RecordReverse($"{label} · 原槽位未变化，{(clicks == 1 ? "补点一次" : "最后一次双击")}");
                        continue;
                    }
                    // A partial receipt (e.g. gold but no inventory update) still gets the full timeout.
                    if (op != "equip" || retries >= 2 || Environment.TickCount64 - sent < 600 ||
                        !before.SameAdvice(after)) continue;
                    await Task.Delay(100, run.Token);
                    if (monitor.PreparationSnapshot()?.Roster is not { } latest || !before.SameAdvice(latest))
                        continue;
                    if (!ReverseInput.Foreground(game)) throw new OperationCanceledException();
                    retry = true;
                    break;
                }
                if (retry)
                {
                    retryCoin = before;
                    RecordReverse($"拖币未确认 · 重新定位并降速重试 {++retries}/2");
                    continue;
                }
                if (confirmed == null)
                {
                    if (op is "equip" or "give" or "discard")
                    {
                        var item = op switch { "equip" => ReverseSteps.Coin, "discard" => name, _ => move!.Gear };
                        var slots = string.Join(",", (before.LoosePositions ?? []).Where(i => i.Name == item).Select(i => i.Col));
                        RecordReverse($"{item}槽位 [{slots}] · {gesture.Width}×{gesture.Height} · 拖动 {target}");
                    }
                    throw new InvalidOperationException($"{label}未确认，已停止");
                }
                retries = 0;
                retryCoin = null;
                steps++;
                RecordReverse($"{label}已确认 · 金币 {data.Shop.Gold} → {confirmed.Shop!.Gold} · 盟约之币 {ReverseSteps.Coins(before)} → {ReverseSteps.Coins(confirmed)}");
                if (op == "buy" && name == ReverseSteps.Name && cycle?.SavingCoin(confirmed) == true)
                    RecordReverse("保留首枚普通盟约之币，等下一枚合成后再拖动");
                if (auto) await Task.Delay(IntervalMs(420), run.Token);
            } while (auto || missing > 0 || retryCoin != null);
        }
        catch (OperationCanceledException) { if (!_closed) RecordReverse("已停止"); }
        catch (Exception ex) { if (!_closed) RecordReverse(ex.Message); }
        finally
        {
            cancel.Stop();
            if (!_closed && _capture.WorkerId != null)
            {
                try { await _capture.ReleaseReverseAsync(); }
                catch (Exception ex) { if (!_closed) RecordReverse($"释放倒转连接失败 · {ex.Message}"); }
            }
            reverseRun = null;
            ReverseLoop.IsEnabled = true;
            ReverseLoop.Content = "启动倒转";
            ReverseAuto.Content = "一键赚钱到 50 金";
            AfaOptions.IsEnabled = ReverseMode.IsEnabled = ReverseLayout.IsEnabled = ReverseTargets.IsEnabled = ReverseActions.IsEnabled = ReverseElevate.IsEnabled = ReverseMethod.IsEnabled = ReverseAuto.IsEnabled = true;
        }
    }
}
