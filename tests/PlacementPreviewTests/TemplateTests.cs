using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Templates;
using Avalonia.Controls.Primitives;
using Avalonia.Input;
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
        var dropdown = new ComboBox { ItemsSource = new[] { "微软雅黑", "宋体", "黑体" }, SelectedIndex = 0 };
        var scroller = new ScrollViewer { Content = new StackPanel
            { Children = { new Border { Height = 120 }, dropdown, new Border { Height = 700 } } } };
        var host = new Window { Width = 450, Height = 350, Content = scroller };
        host.Show();
        Flush();
        dropdown.IsDropDownOpen = true;
        Flush();
        var popup = dropdown.GetTemplateDescendants().OfType<Popup>().Single(p => p.IsOpen);
        int Gap() => popup.Child!.PointToScreen(default).Y - dropdown.PointToScreen(default).Y;
        int gap = Gap();
        scroller.Offset = new Vector(0, 40);
        Flush();
        Check(dropdown.IsDropDownOpen, "小幅滚动保留下拉框");

        Check(Gap() == gap, "滚动时弹层跟随下拉框");
        scroller.ScrollToEnd();
        Flush();
        Check(!dropdown.IsDropDownOpen, "下拉框滚出视野后收起");
        host.Close();
        var op = sim.VisibleOperators.Single(x => x.Name == "空弦");
        var melee = sim.VisibleOperators.Single(x => x.Name == "渡桥");
        Environment.SetEnvironmentVariable("LOCALAPPDATA", GameBridge.ConfigDirectory);
        var oldId = Guid.NewGuid();
        SavedMapTemplateStore.Save(new(oldId, "旧版", DateTimeOffset.UtcNow,
            [new(op.Id, 0, 0, "left", true)], [new(melee.Id, -1, 4, "right", false)]));
        sim.LoadSavedLineups();
        sim.SelectTemplate(sim.SavedLineups.Single(s => s.Id == oldId));
        Check(sim.Slots[0].Elite && sim.Bench[4].Operator == melee, "旧模板迁移");
        Check(sim.DeleteTemplate(sim.SelectedLineup!), "旧模板删除");
        sim.LoadSavedLineups();
        Check(sim.SavedLineups.All(x => x.Id != oldId), "旧模板复活");
        sim.Clear();
        var map1 = sim.Boards.Single(x => x.Id == "act3autochess_m11");
        var map2 = sim.Boards.Single(x => x.Id == "act3autochess_m06");
        var window = new MainWindow(sim, false);
        window.Show();
        void Flush() => Dispatcher.UIThread.RunJobs();
        void Click(Button b) { b.RaiseEvent(new RoutedEventArgs(Button.ClickEvent)); Flush(); }
        void Save()
        {
            window.RaiseEvent(new KeyEventArgs { RoutedEvent = Avalonia.Input.InputElement.KeyDownEvent,
                Key = Key.S, KeyModifiers = KeyModifiers.Control });
            Flush();
        }
        Button Action(Window owner, string name) => owner.GetVisualDescendants().OfType<Button>()
            .First(b => Equals(b.Content, name));
        Flush();
        var create = window.FindControl<Button>("NewTemplateButton")!;
        var selector = window.FindControl<ComboBox>("LineupSelector")!;
        var previous = sim.CurrentId;
        Click(create);
        var draft = sim.CurrentId;
        Check(draft != previous && !sim.HasLineup && !window.OwnedWindows.Any(), "新建只清空");
        sim.Place(op, sim.Slots[2]);
        sim.Equip(sim.Equipment[0], sim.Slots[2]);
        sim.ToggleElite(sim.Slots[2]);
        sim.Place(op, sim.Slots[3]);
        sim.Place(melee, sim.Bench[5]);
        Save();
        var prompt = window.OwnedWindows.Single();
        prompt.GetVisualDescendants().OfType<TextBox>().Single().Text = "测试阵容";
        Flush();
        Click(Action(prompt, "保存"));
        until(() => sim.SelectedLineup != null);
        var id = sim.CurrentId;
        Check(id != draft && sim.SavedLineups.Count == 1, "正式 ID");
        sim.ToggleElite(sim.Bench[5]);
        Save();
        Check(sim.CurrentId == id && !window.OwnedWindows.Any() && sim.SavedLineups.Single().Maps == null, "直接更新");
        Click(create);
        sim.LoadSavedLineups();
        Flush();
        Check(!sim.HasLineup && selector.SelectedItem == null, "刷新不自动套用");
        selector.SelectedItem = sim.SavedLineups.Single();
        Flush();
        Check(sim.Slots[2].Unit is { Elite:true, Equips.Length:1 } &&
              sim.Slots[3].Operator == op && !sim.Slots[3].Elite && sim.Bench[5].Elite && sim.Bench[5].Operator == melee, "选择阵容");
        sim.ToggleMode();
        Check(sim.Board.Id == "unrestricted" && sim.IsPlacingMapTemplate && !sim.HasLineup, "默认无限制悬浮");
        sim.Board = map1;
        Check(sim.IsPlacingMapTemplate && sim.Bench[5].GhostOperator == melee, "悬浮时换图");
        sim.PreviewMapTemplate(sim.Slots[13]);
        Flush();
        var surface = window.FindControl<ItemsControl>("BoardSurface")!;
        var viewport = window.FindControl<ScrollViewer>("BoardScroll")!;
        var log = window.FindControl<ItemsControl>("LogEntries")!;
        var before = (viewport.Bounds, surface.Bounds);
        Check(surface.Bounds.Height > 0, "棋盘已完成布局");
        sim.PlaceMapTemplate(sim.Slots[13]);
        Flush();
        Check(before == (viewport.Bounds, surface.Bounds), "放置提示不改变棋盘尺寸");
        Check(log.Items.OfType<RuntimeLogEntry>().Count(e => e.Heading.Contains("阵容模拟") &&
            e.Message.StartsWith("已放置地图模板")) == 1, "放置提示只记录一次");
        sim.Notice = new string('长', 180);
        Flush();
        Check(before == (viewport.Bounds, surface.Bounds), "长提示不挤压棋盘");
        sim.Notice = "";
        Flush();
        Check(before == (viewport.Bounds, surface.Bounds), "清除提示不改变棋盘尺寸");
        Check(sim.Slots.Count(s => s.Occupied) == 2 && sim.Bench[5].Operator == melee, "拍下阵容");
        var core = sim.Slots.Single(s => s.Elite);
        sim.Face(core, "left");
        sim.SetSalePrice(core, 9);
        sim.Board = map2;
        Check(sim.IsPlacingMapTemplate && !sim.HasLineup, "换图不自动落地");
        sim.CancelMapTemplatePlacement();
        Check(sim.Board == map1 && core.Unit is { SalePrice:9, Direction:"left" }, "取消恢复");
        sim.Board = map2;
        sim.PlaceMapTemplate(sim.Slots[31]);
        Check(sim.Slots.Single(s => s.Elite).Unit is { SalePrice:9, Direction:"left", Equips.Length:1 }, "携带未保存状态");
        Save();
        sim.ToggleMode();
        sim.ApplyOpening(new HashSet<string>(), map1.Id);
        sim.ToggleMode();
        Check(sim.Board == map1 && sim.IsPlacingMapTemplate, "开局地图");
        foreach (var board in sim.FullMaps)
        {
            sim.Board = board;
            Flush();
            Check(sim.IsPlacingMapTemplate && sim.Slots[0].Label == "第 1 行第 1 格", "切图悬浮");
            Click(window.FindControl<Button>("MapPreviewButton")!);
            var preview = window.OwnedWindows.Single();
            Check(preview.Title == board.Name + " · 地图预览", "地图预览");
            preview.Close();
            Flush();
        }
        Click(create);
        selector.SelectedItem = sim.SavedLineups.Single();
        Flush();
        Check(sim.IsPlacingMapTemplate && sim.CurrentId == id, "详细地图下拉直接悬浮");
        sim.PlaceMapTemplate(sim.Slots[31]);
        Flush();
        var tabs = window.FindControl<TabControl>("WorkspaceTabs")!;
        tabs.SelectedIndex = 3;
        Flush();
        var settings = window.FindControl<SettingsView>("SettingsPage")!;
        var timing = settings.FindControl<ComboBox>("HighlightModeSelector")!;
        timing.SelectedIndex = 1;
        Check(settings.HighlightMode == 1, "快速高亮");
        timing.SelectedIndex = 0;
        var calibration = settings.GetVisualDescendants().OfType<NumericUpDown>().ToArray();
        var zoom = calibration.Single(n => n.Minimum == 70 && n.Maximum == 120);
        zoom.Value = 90;
        Flush();
        Check(settings.ShopScale == 90, "监听高亮缩放");
        zoom.Value = 100;
        settings.ShopOffsetX = 12;
        settings.ShopOffsetY = -5;
        Click(settings.FindControl<Button>("CompactSlots")!);
        Check(settings.ShopScale == 90 && settings.ShopOffsetX == 0 && settings.ShopOffsetY == 0, "紧凑布局校准");
        zoom.Value = 100;
        var methods = settings.FindControl<ComboBox>("PcMethodSelector")!;
        Check(!methods.IsVisible, "模拟器隐藏 PC 截图方式");
        settings.Selected = settings.Devices.Single(d => d.Id == "pc");
        Flush();
        Check(methods.IsVisible && settings.PcMethod.Id == "FramePool", "PC 默认 WGC");
        methods.SelectedIndex = 1;
        Flush();
        Check(settings.CaptureService?.PcMethod == "PrintWindow", "截图服务同步方式");
        Click(settings.FindControl<Button>("ManageTemplateButton")!);
        var dialog = window.OwnedWindows.Single();
        var tiles = dialog.GetVisualDescendants().OfType<Image>().Where(i => i.Source == op.Portrait).ToArray();
        Check(tiles.Length == 2 && !dialog.GetVisualDescendants().OfType<Image>().Any(i => i.Source == melee.Portrait),
            "场上头像保留重复干员并排除备战席");
        Check(!dialog.GetVisualDescendants().OfType<TextBlock>().Any(t => Guid.TryParse(t.Text, out _)), "不展示模板 ID");

        Click(Action(dialog, "拷贝"));
        Check(sim.SavedLineups.Count == 2 && sim.CurrentId == id && sim.SavedLineups[0].Id != id, "独立副本");
        Click(Action(dialog, "重命名"));
        var rename = dialog.OwnedWindows.Single();
        rename.GetVisualDescendants().OfType<TextBox>().Single().Text = "另一个";
        Flush();
        Click(Action(rename, "保存"));
        until(() => sim.SavedLineups[0].Name == "另一个");
        Click(Action(dialog, "删除"));
        Click(Action(dialog, "确认删除"));
        Check(sim.SavedLineups.Single().Id == id && sim.HasLineup, "隔离删除");
        dialog.Close();
        tabs.SelectedIndex = 0;
        Flush();
        Click(create);
        sim.Place(melee, sim.Bench[8]);
        Check(sim.SaveTemplate("仅备战席"), "仅备战席");
        sim.ToggleMode();
        Check(sim.Bench[8].Operator == melee && sim.Slots.All(s => s.Empty), "纯备战阵容");
        until(() => !sim.ShowUpdating);
        window.Close();
        Console.WriteLine("PASS legacy migration, Ctrl+S, portable roster, floating placement, map preview and template management");
    }
}
