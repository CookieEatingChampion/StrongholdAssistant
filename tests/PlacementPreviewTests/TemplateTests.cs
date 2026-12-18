using Avalonia.Controls;
using Avalonia.Headless;
using Avalonia.Threading;
using Avalonia.VisualTree;
using Avalonia.Interactivity;
using StrongholdAssistant.Desktop;

internal static class TemplateTests
{
    internal static void Run(SimulatorViewModel sim, Action<Func<bool>> until)
    {
        void Check(bool ok, string test)
        {
            if (!ok) throw new Exception(test + " · " + sim.Notice);
        }
        var op = sim.VisibleOperators.Single(x => x.Name == "空弦");
        var melee = sim.VisibleOperators.Single(x => x.Name == "渡桥");
        var oldId = Guid.NewGuid();
        SavedMapTemplateStore.Save(new(oldId, "旧版", DateTimeOffset.UtcNow,
            [new(op.Id, 0, 0, "left", true)], [new(melee.Id, -1, 4, "right", false)]));
        sim.LoadSavedLineups();
        sim.SelectedLineup = sim.SavedLineups.Single(s => s.Id == oldId);
        sim.ApplySavedLineup();
        Check(sim.Slots[0].Elite && sim.Bench[4].Operator == melee, "旧模板迁移");
        Check(sim.DeleteTemplate(sim.SelectedLineup!), "旧模板删除");
        sim.LoadSavedLineups();
        Check(sim.SavedLineups.All(x => x.Id != oldId), "旧模板复活");
        sim.Clear();
        var map1 = sim.Boards.Single(x => x.Id == "act3autochess_m11");
        var map2 = sim.Boards.Single(x => x.Id == "act3autochess_m06");
        sim.Board = map2;
        sim.Place(melee, sim.Bench[1]);
        sim.Board = sim.Boards[0];
        sim.Place(op, sim.Slots[2]);
        sim.Equip(sim.Equipment[0], sim.Slots[2]);
        sim.ToggleElite(sim.Slots[2]);
        sim.Place(op, sim.Slots[7]);
        sim.Place(melee, sim.Slots[8]);
        sim.Place(melee, sim.Bench[5]);
        var window = new MainWindow(sim, false);
        window.Show();
        Dispatcher.UIThread.RunJobs();
        Check(sim.SaveTemplate("同名阵容"), "新建");
        var id = sim.SelectedLineup!.Id;
        Check(sim.SaveTemplate("同名阵容") && sim.SelectedLineup!.Id != id, "同名另存");
        var other = sim.SelectedLineup!;
        sim.SelectedLineup = sim.SavedLineups.Single(s => s.Id == id);
        sim.ApplySavedLineup();
        sim.Board = map1;
        var core = sim.Slots.Single(s => s.Elite);
        var target = sim.Slots.Last(s => s.Empty && s.Deployable);
        sim.Move(core, target);
        sim.SetSalePrice(target, 7);
        sim.Face(target, "left");
        Check(sim.SaveTemplate("同名阵容", sim.SelectedLineup), "地图更新");
        Check(sim.SelectedLineup!.Id == id, "更新保留 ID");
        Dispatcher.UIThread.RunJobs();
        using var frame = window.CaptureRenderedFrame();
        frame!.Save(Path.Combine(AppContext.BaseDirectory,"template.png"));
        void Click(Button b) => b.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        var tabs = window.FindControl<TabControl>("WorkspaceTabs")!;
        tabs.SelectedIndex = 4;
        Dispatcher.UIThread.RunJobs();
        var settings = window.FindControl<SettingsView>("SettingsPage")!;
        Click(settings.FindControl<Button>("ManageTemplateButton")!);
        Dispatcher.UIThread.RunJobs();
        var dialog = window.OwnedWindows.Single();
        using var details = dialog.CaptureRenderedFrame();
        details!.Save(Path.Combine(AppContext.BaseDirectory, "template-details.png"));
        Button ActionButton(string text) => dialog.GetVisualDescendants().OfType<Button>().Single(b => Equals(b.Content, text));
        Click(ActionButton("删除模板"));
        Dispatcher.UIThread.RunJobs();
        Check(ActionButton("确认删除").IsVisible && sim.SelectedLineup?.Id == id, "删除二次确认");
        Click(ActionButton("取消"));
        tabs.SelectedIndex = 0;
        Dispatcher.UIThread.RunJobs();
        foreach (var board in sim.FullMaps)
        {
            sim.Board = board;
            Dispatcher.UIThread.RunJobs();
            Check(sim.Slots.All(s => s.Deployable || !s.Occupied), $"禁放格 {board.Name}");
            Check(sim.Slots[0].Label == "第 1 行第 1 格", "可见坐标");
            Click(window.FindControl<Button>("MapPreviewButton")!);
            Dispatcher.UIThread.RunJobs();
            var preview = window.OwnedWindows.Single();
            Check(preview.Title == board.Name + " · 地图预览", "地图预览");
            if (board == map1) Check(preview.Content is TabControl, "原图与地块切换");
            preview.Close();
            Dispatcher.UIThread.RunJobs();
        }
        Dispatcher.UIThread.RunJobs();
        sim.Board = map2;
        Check(sim.Slots.Count(s => s.Occupied) == 3 && sim.Bench[5].Operator == melee &&
              sim.Bench[1].Empty && sim.Slots.All(s => !s.Occupied || s.Deployable && !(s.High && s.Operator!.Melee)), "跨图自动放置");
        sim.Face(sim.Slots.Single(s => s.Elite), "down");
        Check(sim.SaveTemplate("同名阵容", sim.SelectedLineup), "第二张地图更新");
        sim.Board = map1;
        Check(target.Unit is { Direction: "left", SalePrice: 7, Elite: true, Equips.Length: 1 }, "专属布局还原");
        sim.ToggleMode();
        Check(sim.Slots[2].Elite && sim.Slots[7].Operator == op && !sim.Slots[7].Elite && sim.Bench[5].Operator == melee, "简易模式同名副本");
        Check(sim.RenameTemplate(sim.SelectedLineup!, "改名"), "改名");
        sim.LoadSavedLineups();
        Check(sim.SelectedLineup is { Name: "改名" } current && current.Id == id, "持久化");
        sim.Board = map2;
        Check(sim.Slots.Single(s => s.Elite).Unit!.Direction == "down", "独立朝向");
        sim.StopTemplateFollow();
        Check(sim.Bench[1].Operator == melee && sim.Bench[5].Empty && !sim.IsLinked, "原草稿还原");
        Check(sim.DeleteTemplate(sim.SelectedLineup!), "删除");
        sim.LoadSavedLineups();
        Check(sim.SavedLineups.All(s => s.Id != id) && sim.SavedLineups.Any(s => s.Id == other.Id), "删除隔离");
        sim.Clear();
        sim.Place(melee, sim.Bench[8]);
        Check(sim.SaveTemplate("仅备战席"), "仅备战席");
        sim.ToggleMode();
        Check(sim.Bench[8].Operator == melee && sim.Slots.All(s => s.Empty), "纯备战阵容");
        tabs.SelectedIndex = 4;
        Dispatcher.UIThread.RunJobs();
        Click(settings.FindControl<Button>("ClearBoardButton")!);
        Check(!sim.HasLineup && !sim.IsLinked && tabs.SelectedIndex == 0, "从设置清空棋盘");
        tabs.SelectedIndex = 4;
        Dispatcher.UIThread.RunJobs();
        Click(settings.FindControl<Button>("ApplyLineupButton")!);
        Check(sim.Bench[8].Operator == melee && sim.IsLinked && tabs.SelectedIndex == 0, "从设置应用模板");
        until(() => !sim.ShowUpdating);
        window.Close();
        Console.WriteLine("PASS legacy migration, CRUD, duplicate units, map layouts, auto placement, bench and draft restore");
    }
}
