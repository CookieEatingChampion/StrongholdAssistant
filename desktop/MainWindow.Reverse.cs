using Avalonia.Controls;
using Avalonia.Interactivity;
using Avalonia.Threading;

namespace StrongholdAssistant.Desktop;

internal static class ReverseSteps
{
    internal const string Name = "诗怀雅";
    internal const string Coin = "盟约之币";
    internal static int Coins(CurrentRoster roster) => roster.Loose?.Count(s => s == Coin) ?? 0;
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
        var units = roster.Units.Where(u => u.Name == Name).ToArray();
        if (units is not [{ Row: -1, Col: >= 0 and < 10, Elite: false } unit])
            throw new InvalidOperationException("备战区需要有唯一一名未精锐的诗怀雅");
        if (op == "sell" && unit.Equipment.Length > 0) throw new InvalidOperationException("诗怀雅仍携带装备，已取消出售");
        if (op == "equip" && Coins(roster) == 0) throw new InvalidOperationException("未同步到未穿戴的盟约之币");
        return unit.Col;
    }

    internal static bool Confirmed(string op, CurrentRoster before, CurrentRoster after)
    {
        if (before.Session != after.Session || before.Round != after.Round ||
            before.Shop is not { } old || after.Shop is not { } shop) return false;
        return op switch
        {
            "refresh" => !old.Offers.SequenceEqual(shop.Offers),
            "buy" => old.Offers.FirstOrDefault(o => !o.Item && o.Name == Name) is { } purchased &&
                shop.Gold < old.Gold && !shop.Offers.Any(o => o.Slot == purchased.Slot && o.Name == Name),
            "equip" => Coins(after) < Coins(before) && shop.Gold > old.Gold,
            "sell" => !after.Units.Any(u => u.Name == Name) && shop.Gold > old.Gold,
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

    private async void ReverseStep(object? sender, RoutedEventArgs e)
    {
        if (sender is not Button { Tag: string op } button || !ReverseActions.IsEnabled) return;
        ReverseActions.IsEnabled = ReverseElevate.IsEnabled = false;
        var monitor = ScenePage.Monitor;
        void Record(string text)
        {
            var line = $"{DateTime.Now:HH:mm:ss}　{button.Content}　{text}";
            reverseHistory.Enqueue(line);
            if (reverseHistory.Count > 10) reverseHistory.Dequeue();
            ReverseHistory.Text = string.Join("\n", reverseHistory.Reverse());
            AppendLog("电表倒转", line);
        }
        try
        {
            var before = monitor.PreparationSnapshot()?.Roster ??
                throw new InvalidOperationException("等待六本休整期商店同步 · " + monitor.Status);
            int slot = ReverseSteps.Slot(op, before);
            string method = ReverseMethod.SelectedIndex == 1 ? "PostMessageWithCursorPos" : "Seize";
            Record($"Maa · {method} · 正在切换游戏窗口并定位");
            var game = await ReverseInput.FocusAsync();
            var locating = _capture.LocateReverseAsync(game, op, slot, method, before.Units);
            while (!locating.IsCompleted)
            {
                if (_closed || ReverseInput.EscapeHeld || WorkspaceTabs.SelectedItem != ToolsTab)
                {
                    _ = locating.ContinueWith(t => _ = t.Exception, TaskContinuationOptions.OnlyOnFaulted);
                    throw new InvalidOperationException("已取消定位");
                }
                await Task.WhenAny(locating, Task.Delay(40));
            }
            var gesture = await locating;
            var access = ReversePermissions.Read(_capture.WorkerId, game);
            Record(access.Status);
            if (access.Mismatch)
                throw new InvalidOperationException("游戏以管理员运行，Maa 为普通权限。请让两者使用相同权限后重试。");
            bool Unchanged()
            {
                var current = monitor.PreparationSnapshot()?.Roster;
                return !_closed && current != null && before.SameAdvice(current);
            }
            var target = string.Join(",", gesture.Start);
            if (gesture.End != null) target += " → " + string.Join(",", gesture.End);
            if (gesture.BenchColumn is int col) target += $" · 画面左起第 {col+1} 格";
            Record($"客户区 {gesture.Width}×{gesture.Height} · 商店 {gesture.Scale:P0} · {target}");
            if (!Unchanged() || ReverseInput.EscapeHeld || WorkspaceTabs.SelectedItem != ToolsTab)
                throw new InvalidOperationException("已取消，窗口或局内状态已变化");
            await _capture.ExecuteReverseAsync(gesture.Ticket);
            for (int i=0; i<25 && !_closed; i++)
            {
                await Task.Delay(100);
                if (monitor.PreparationSnapshot()?.Roster is not { } after ||
                    !ReverseSteps.Confirmed(op, before, after)) continue;
                Record($"已确认 · 金币 {before.Shop!.Gold} → {after.Shop!.Gold} · 盟约之币 {ReverseSteps.Coins(before)} → {ReverseSteps.Coins(after)}");
                return;
            }
            if (!_closed) Record("Maa 已执行，2.5 秒内未确认结果，请检查游戏画面。没有重试。");
        }
        catch (Exception ex) { if (!_closed) Record(ex.Message); }
        finally { ReverseActions.IsEnabled = ReverseElevate.IsEnabled = true; }
    }
}
