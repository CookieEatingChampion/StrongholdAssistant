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

    internal static string? Next(CurrentRoster roster, LiveBond[] bonds)
    {
        if (roster.Shop is not { Level: 6 } shop) throw new InvalidOperationException("需要六本商店");
        if (!bonds.Any(b => b is { Name: "投资人", Active: true, Stacks: >= 100 }) ||
            !bonds.Any(b => b is { Name: "奇迹", Active: true, Stacks: >= 325 }))
            throw new InvalidOperationException("需要已激活的投资人 ≥ 100 层、奇迹 ≥ 325 层");
        if (Coins(roster) > 0) return "equip";
        if (roster.Units.Any(u => u.Name == Name)) return "sell";
        if (shop.Gold >= Goal) return null;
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
    private readonly Queue<string> reverseHistory = new();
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
            ReverseHistory.Text = "已取消管理员授权，当前助手继续运行。";
        }
        catch (Exception error) { ReverseHistory.Text = $"重启失败 · {error.Message}"; }
    }

    private void BindReverse()
    {
        var timer = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(400) };
        long nextCheck = 0;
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
            var monitor = ScenePage.Monitor;
            if (monitor.PreparationSnapshot() is not { } data)
            {
                ReverseLive.Text = ScenePage.Listening ? monitor.Status : "监听未开启 · 请先到「局内辅助」启动进程";
                return;
            }
            var layers = string.Join("　", data.Progress.Bonds.Where(b => b.Name is "投资人" or "奇迹")
                .Select(b => $"{b.Name} {b.Stacks}{(b.Active ? "" : "（未激活）")}"));
            var swire = data.Roster.Units.FirstOrDefault(u => u.Name == ReverseSteps.Name);
            var position = swire == null ? "未持有" : swire.Row < 0 ? $"备战区 · 同步槽位 {swire.Col+1}" : "场上";
            var slots = string.Join("、", data.Shop.Offers.Where(o => o.Name == ReverseSteps.Name).Select(o => o.Slot));
            ReverseLive.Text = $"{data.Roster.Turn}　{data.Shop.Level} 本　{data.Shop.Gold} 金　{layers}\n" +
                $"诗怀雅 · {position}　商店 · {(slots.Length == 0 ? "未出现" : "右起 " + slots)}　盟约之币 · {ReverseSteps.Coins(data.Roster)} 枚";
        }
        timer.Tick += (_, _) => Update();
        ReverseLive.AttachedToVisualTree += (_, _) => { Update(); timer.Start(); };
        ReverseLive.DetachedFromVisualTree += (_, _) => timer.Stop();
    }

    private CancellationTokenSource? reverseRun;
    // 刷新不校验商店变化：固定间隔后直接按最新快照重新决策，未收到新快照时会继续刷新。
    private const int ReverseRefreshCadenceMs = 350;

    private void RecordReverse(string text)
    {
        var line = $"{DateTime.Now:HH:mm:ss}　{text}";
        reverseHistory.Enqueue(line);
        if (reverseHistory.Count > 10) reverseHistory.Dequeue();
        ReverseHistory.Text = string.Join("\n", reverseHistory.Reverse());
        AppendLog("电表倒转", line);
    }

    private async void ReverseStep(object? sender, RoutedEventArgs e)
    {
        if (sender is not Button { Tag: string mode }) return;
        if (reverseRun != null)
        {
            if (mode == "auto") reverseRun.Cancel();
            return;
        }
        bool auto = mode == "auto";
        using var run = new CancellationTokenSource();
        reverseRun = run;
        ReverseActions.IsEnabled = ReverseElevate.IsEnabled = ReverseMethod.IsEnabled = false;
        ReverseAuto.IsEnabled = auto;
        if (auto) ReverseAuto.Content = "停止赚钱  ·  Esc";
        var monitor = ScenePage.Monitor;
        var cancel = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(40) };
        cancel.Tick += (_, _) =>
        {
            if (_closed || ReverseInput.EscapeHeld || WorkspaceTabs.SelectedItem != ToolsTab) run.Cancel();
        };
        cancel.Start();
        try
        {
            var initial = monitor.PreparationSnapshot() ??
                throw new InvalidOperationException("等待六本休整期商店同步 · " + monitor.Status);
            string method = ReverseMethod.SelectedIndex == 1 ? "PostMessageWithCursorPos" : "Seize";
            nint game = 0;
            int steps = 0;
            int? refreshGold = null;
            do
            {
                run.Token.ThrowIfCancellationRequested();
                var data = monitor.PreparationSnapshot() ?? throw new InvalidOperationException("已离开休整期或同步中断");
                var before = data.Roster;
                if (before.Session != initial.Roster.Session || before.Round != initial.Roster.Round)
                    throw new InvalidOperationException("对局或回合已切换");
                if (auto && refreshGold is int lastGold && before.Shop is { } checkedShop && checkedShop.Gold < lastGold)
                    throw new InvalidOperationException("刷新发生扣金，已停止");
                var op = auto ? ReverseSteps.Next(before, data.Progress.Bonds) : mode;
                if (op == null)
                {
                    RecordReverse($"已完成 · {data.Shop.Gold} 金 · 共 {steps} 步");
                    break;
                }
                if (auto && op != "refresh") refreshGold = null;
                int slot = ReverseSteps.Slot(op, before);
                string label = op switch { "buy" => "购买诗怀雅", "equip" => "消耗盟约之币", "sell" => "售出诗怀雅", _ => "刷新" };
                if (game == 0)
                {
                    RecordReverse($"Maa · {method} · 正在定位游戏");
                    game = await ReverseInput.FocusAsync();
                }
                if (!ReverseInput.Foreground(game)) throw new InvalidOperationException("游戏失去焦点");
                run.Token.ThrowIfCancellationRequested();
                var gesture = await _capture.LocateReverseAsync(game, op, slot, method, before).WaitAsync(run.Token);
                var access = ReversePermissions.Read(_capture.WorkerId, game);
                if (steps == 0) RecordReverse(access.Status);
                if (access.Mismatch) throw new InvalidOperationException("游戏权限更高，请使用相同权限后重试");
                var target = string.Join(",", gesture.Start);
                if (gesture.End != null) target += " → " + string.Join(",", gesture.End);
                if (gesture.BenchColumn is int col) target += $" · 左起第 {col+1} 格";
                RecordReverse($"{label} · {gesture.Width}×{gesture.Height} · {gesture.Scale:P0} · {target}");
                run.Token.ThrowIfCancellationRequested();
                var live = monitor.PreparationSnapshot();
                if (_closed || ReverseInput.EscapeHeld || !ReverseInput.Foreground(game) || live == null)
                    throw new InvalidOperationException("已取消，窗口或局内状态已变化");
                if (!before.SameAdvice(live.Value.Roster) ||
                    auto && ReverseSteps.Next(live.Value.Roster, live.Value.Progress.Bonds) != op)
                {
                    // 自动模式还没发送这次输入，按刚同步到的新快照重新决策即可。
                    if (auto) continue;
                    throw new InvalidOperationException("已取消，窗口或局内状态已变化");
                }
                await _capture.ExecuteReverseAsync(gesture.Ticket);
                if (op == "refresh")
                {
                    steps++;
                    RecordReverse($"刷新已执行 · 金币 {data.Shop.Gold} · 盟约之币 {ReverseSteps.Coins(before)}");
                    if (!auto) break;
                    refreshGold = data.Shop.Gold;
                    await Task.Delay(ReverseRefreshCadenceMs, run.Token);
                    continue;
                }
                CurrentRoster? confirmed = null;
                for (int i=0; i<25; i++)
                {
                    await Task.Delay(100, run.Token);
                    if (monitor.PreparationSnapshot()?.Roster is not { } after) continue;
                    if (after.Round != before.Round || after.Session != before.Session)
                        throw new InvalidOperationException("回合或对局已变化");
                    if (!ReverseSteps.Confirmed(op, before, after)) continue;
                    confirmed = after;
                    break;
                }
                if (confirmed == null) throw new InvalidOperationException($"{label}未确认，已停止，未重试");
                steps++;
                RecordReverse($"{label}已确认 · 金币 {data.Shop.Gold} → {confirmed.Shop!.Gold} · 盟约之币 {ReverseSteps.Coins(before)} → {ReverseSteps.Coins(confirmed)}");
                if (auto) await Task.Delay(420, run.Token);
            } while (auto);
        }
        catch (OperationCanceledException) { if (!_closed) RecordReverse("已停止"); }
        catch (Exception ex) { if (!_closed) RecordReverse(ex.Message); }
        finally
        {
            cancel.Stop();
            reverseRun = null;
            ReverseAuto.Content = "一键赚钱到 50 金";
            ReverseActions.IsEnabled = ReverseElevate.IsEnabled = ReverseMethod.IsEnabled = ReverseAuto.IsEnabled = true;
        }
    }
}
