using Avalonia;
using Avalonia.Controls;
using Avalonia.Controls.Primitives;
using Avalonia.Input;
using Avalonia.Interactivity;
using Avalonia.Media;
using SukiUI.Controls;

namespace StrongholdAssistant.Desktop;

public sealed partial class MainWindow : SukiWindow
{
    private readonly SimulatorViewModel _simulator;
    private readonly CaptureWorker _capture = new();
    private TrayIcon? _tray;
    private bool _openedInitialized;
    private bool _closed;
    private double _zoom = 1;

    public MainWindow() : this(new SimulatorViewModel(), true) { }

    internal MainWindow(SimulatorViewModel simulator, bool initializeServices)
    {
        _simulator = simulator;
        InitializeComponent();
        DataContext = _simulator;
        SettingsPage.CaptureService = _capture;
        SettingsPage.TemplatePanel.DataContext = _simulator;
        SettingsPage.ManageTemplateButton.Click += ManageTemplate;
        SettingsPage.ApplyLineupButton.Click += (_, _) =>
        {
            _simulator.ApplySavedLineup();
            WorkspaceTabs.SelectedIndex = 0;
        };
        SettingsPage.ClearBoardButton.Click += (_, _) =>
        {
            _simulator.Clear();
            WorkspaceTabs.SelectedIndex = 0;
        };
        OpeningPage.PrepareRecommendations = RecommendationPage.PrepareCards;
        _capture.RoundChanged += round =>
        {
            _simulator.SetRound(round);
            AppendLog("回合识别", $"第 {round} 回合");
        };
        _capture.StatusChanged += text => _simulator.ShopStatus = text;
        _capture.Stopped += reason =>
        {
            HighlightButton.IsChecked = false;
            AppendLog("截图连接", reason);
        };
        _simulator.TargetOperatorsChanged += () => _ = UpdateHighlightAsync();
        SettingsPage.HighlightSettingsChanged += () => _ = UpdateHighlightAsync();
        SettingsPage.PreferencesChanged += OpeningPage.RefreshPreferredBans;
        BoardScroll.ScrollChanged += (_, _) => DrawDirectionGuide();
        _simulator.PropertyChanged += (_, e) =>
        {
            if (e.PropertyName == nameof(SimulatorViewModel.ChoosingFacing) && !_simulator.ChoosingFacing)
                DirectionBoard.Update(null);
            if (e.PropertyName != nameof(SimulatorViewModel.Board))
                return;
            CancelDirection();
            _zoom = 1;
            FitBoardSurface();
        };
        Opened += async (_, _) =>
        {
            if (initializeServices && !_openedInitialized)
            {
                _openedInitialized = true;
                _simulator.LoadSavedLineups();
                await Task.WhenAll(LoadWorkbenchAsync(), SettingsPage.LoadSettingsAsync());
                SetupTray();
                SettingsPage.StartUpdates();
                if (!SettingsPage.Configured)
                {
                    WorkspaceTabs.SelectedItem = SettingsTab;
                    SettingsPage.ShowStartupIssue(string.IsNullOrWhiteSpace(SettingsPage.Status)
                        ? "首次使用，请先在设备选择中选择并保存截图设备。OCR 正在后台预加载。"
                        : $"读取设备设置失败：{SettingsPage.Status}");
                }
                _ = WarmStartupAsync(SettingsPage.Configured);
            }
            FitBoardSurface();
        };
        Closed += (_, _) =>
        {
            _closed = true;
            _tray?.Dispose();
            _capture.Dispose();
            SettingsPage.StopUpdates();
            OpeningPage.Dispose();
            ScenePage.Dispose();
            _simulator.Dispose();
        };
        BindBoardInteraction();
        BindRuntimeLog();
    }

    private async Task WarmStartupAsync(bool connect)
    {
        var device = SettingsPage.Selected;
        try
        {
            var warmup = await _capture.WarmupAsync(device.Id, connect);
            if (_closed) return;
            AppendLog("启动预加载", warmup.OcrReady ? "OCR 模型已加载" : $"OCR 暂不可用：{warmup.OcrError}");
            if (!connect || SettingsPage.Selected.Id != device.Id)
                return;
            if (!warmup.Connected)
            {
                SettingsPage.ShowStartupIssue($"未能连接 {device.Name}：{warmup.DeviceError}。请检查设备并使用截图测试。");
                WorkspaceTabs.SelectedItem = SettingsTab;
            }
            else
                AppendLog("启动预加载", $"已连接 {device.Name}，后续截图复用此连接");
        }
        catch (Exception error)
        {
            if (_closed) return;
            AppendLog("启动预加载", error.Message);
            if (connect && SettingsPage.Selected.Id == device.Id)
            {
                SettingsPage.ShowStartupIssue($"设备预连接失败：{error.Message}。请在设置中检查设备。");
                WorkspaceTabs.SelectedItem = SettingsTab;
            }
        }
    }

    internal void ImportLineup(RecommendationCard card)
    {
        if (!_simulator.ImportLineup(card)) return;
        WorkspaceTabs.SelectedIndex = 0;
        _ = UpdateHighlightAsync();
    }

    private void StopRoundFollow(object? sender, RoutedEventArgs e) => _simulator.StopFollowing();

    private void ChooseOperator(object? sender, RoutedEventArgs e)
    {
        if (sender is Button { DataContext: OperatorCard card })
            _simulator.Select(card);
    }

    private void QuickDeployOperator(object? sender, TappedEventArgs e)
    {
        if (sender is Button { DataContext: OperatorCard card })
        {
            _simulator.QuickDeploy(card);
            e.Handled = true;
        }
    }

    private void FilterBond(object? sender, TappedEventArgs e)
    {
        if (sender is Border { DataContext: BondProgress bond })
            _simulator.FilterBond(bond);
    }

    private async void TogglePreferred(object? sender, RoutedEventArgs e)
    {
        if (sender is Button { DataContext: OperatorCard card } button)
        {
            button.IsEnabled = false;
            try { await _simulator.TogglePreferredAsync(card); }
            finally { button.IsEnabled = true; }
        }
    }

    private void ClickSlot(object? sender, RoutedEventArgs e)
    {
        if (sender is Button { DataContext: BoardSlot slot } && !_simulator.ChoosingFacing)
        {
            if (_simulator.IsPlacingMapTemplate)
            {
                _simulator.PlaceMapTemplate(slot);
                return;
            }
            _simulator.PlaceSelected(slot);
            if (_simulator.ChoosingFacing)
                DrawDirectionGuide();
        }
    }

    private void ReleaseSlotPointer(object? sender, PointerReleasedEventArgs e)
    {
        if (e.InitialPressMouseButton == MouseButton.Right && sender is Button { DataContext: BoardSlot slot })
        {
            _simulator.Inspect(slot);
            e.Handled = true;
        }
    }

    private void OnSlotKeyDown(object? sender, KeyEventArgs e)
    {
        if (e.Key == Key.Delete && sender is Button { DataContext: BoardSlot slot })
        {
            _simulator.Remove(slot);
            e.Handled = true;
        }
    }

    private void ToggleElite(object? sender, RoutedEventArgs e)
    {
        if (_simulator.Inspected is { } slot) _simulator.ToggleElite(slot);
    }
    private void SetAllElite(object? sender, RoutedEventArgs e) => _simulator.SetLineupElite(true);
    private void ClearAllElite(object? sender, RoutedEventArgs e) => _simulator.SetLineupElite(false);

    private void RemoveInspected(object? sender, RoutedEventArgs e)
    {
        if (_simulator.Inspected is { } slot) _simulator.Remove(slot);
    }
    private void RemoveEquipment(object? sender, RoutedEventArgs e)
    {
        if (_simulator.Inspected is { } slot) _simulator.Unequip(slot);
    }
    private void ApplyTransfer(object? sender, RoutedEventArgs e)
    {
        if (sender is Button { DataContext: TransferOption pair } && _simulator.Inspected is { } slot)
            _simulator.EquipTransfer(pair, slot);
    }

    private async void ApplyEquipment(object? sender, RoutedEventArgs e)
    {
        if (sender is Button { DataContext: EquipmentCard equipment } && _simulator.Inspected is { } slot)
            await ApplyEquipmentAsync(equipment, slot);
    }

    private async Task ApplyEquipmentAsync(EquipmentCard equipment, BoardSlot slot)
    {
        if (!_simulator.CanEquip(slot) || slot.Unit is not { } unit)
            return;
        if (unit.Equips.Length < 2)
        {
            _simulator.Equip(equipment, slot);
            return;
        }

        var dialog = Dialog("替换装备", 445, 162);
        dialog.CanResize = false;
        var left = new Button { Content = "替换左侧装备" };
        var right = new Button { Content = "替换右侧装备" };
        var cancel = new Button { Content = "取消", IsCancel = true };
        ToolTip.SetTip(left, unit.Equips[0].Name);
        ToolTip.SetTip(right, unit.Equips[1].Name);
        left.Click += (_, _) => dialog.Close(0);
        right.Click += (_, _) => dialog.Close(1);
        cancel.Click += (_, _) => dialog.Close();
        dialog.Content = new StackPanel
        {
            Margin = new Thickness(14), Spacing = 12,
            Children =
            {
                new TextBlock
                {
                    Text = $"将「{equipment.Name}」装备给{unit.Operator.Name}，请选择要替换的一侧。",
                    TextWrapping = TextWrapping.Wrap
                },
                new WrapPanel { ItemSpacing = 8, LineSpacing = 6, Children = { left, right, cancel } }
            }
        };

        var replaceIndex = await dialog.ShowDialog<int?>(this);
        if (replaceIndex is int index && ReferenceEquals(slot.Unit, unit) && _simulator.Slots.Contains(slot))
            _simulator.Equip(equipment, slot, index);
    }
    private async Task EditJianleiRoundsAsync()
    {
        var dialog = Dialog("坚雷分队 · 当前回合", 320, 158);
        dialog.CanResize = false;
        var rounds = new NumericUpDown { Minimum = 1, Maximum = 999, Value = _simulator.JianleiRounds };
        var save = new Button { Content = "应用", IsDefault = true };
        var cancel = new Button { Content = "取消", IsCancel = true };
        save.Click += (_, _) => dialog.Close((int?)rounds.Value);
        cancel.Click += (_, _) => dialog.Close();
        dialog.Content = new StackPanel
        {
            Margin = new Thickness(14), Spacing = 10,
            Children =
            {
                new TextBlock { Text = "输入当前回合数，作为目标干员的战斗中叠层上限加值。" },
                rounds,
                new WrapPanel { ItemSpacing = 8, Children = { save, cancel } }
            }
        };
        if (await dialog.ShowDialog<int?>(this) is int value)
            _simulator.SetJianleiRounds(value);
    }

    private async void EditSalePrice(object? sender, RoutedEventArgs e)
    {
        if (_simulator.Inspected is not { } slot)
            return;
        var price = new NumericUpDown { Minimum = 0, Maximum = 999, Value = slot.Unit?.SalePrice };
        var dialog = Dialog("预计售出价", 275, 150);
        var confirm = new Button { Content = "应用" };
        var clear = new Button { Content = "清除" };
        var actions = new StackPanel { Orientation = Avalonia.Layout.Orientation.Horizontal, Spacing = 8 };
        actions.Children.Add(confirm);
        actions.Children.Add(clear);
        var body = new StackPanel { Margin = new Thickness(12), Spacing = 8 };
        body.Children.Add(price);
        body.Children.Add(actions);
        dialog.Content = body;
        confirm.Click += (_, _) => { _simulator.SetSalePrice(slot, (int?)price.Value); dialog.Close(); };
        clear.Click += (_, _) => { _simulator.SetSalePrice(slot, null); dialog.Close(); };
        await dialog.ShowDialog(this);
    }

    private async void PreviewMap(object? sender, RoutedEventArgs e)
    {
        var dialog = Dialog($"{_simulator.Board.Name} · 地图预览", 900, 560);
        var tiles = new UniformGrid { Columns = _simulator.Columns, Margin = new Thickness(10) };
        foreach (var slot in _simulator.Slots)
        {
            var label = slot.Marker.Length > 0 ? slot.Marker + "门" :
                !slot.Deployable ? "禁放" : slot.High ? "高台" : "地面";
            var tile = new Border
            {
                Background = slot.TileColor, CornerRadius = new CornerRadius(7), Margin = new Thickness(2),
                Child = new TextBlock
                {
                    Text = label, Foreground = label == "禁放" && slot.TileColor is ISolidColorBrush brush &&
                        brush.Color.R < 90 ? Brushes.White : Brushes.Black,
                    HorizontalAlignment = Avalonia.Layout.HorizontalAlignment.Center,
                    VerticalAlignment = Avalonia.Layout.VerticalAlignment.Center
                }
            };
            ToolTip.SetTip(tile, $"{slot.Label} · {slot.TileName}");
            tiles.Children.Add(tile);
        }
        using var bitmap = ReadReference(_simulator.MapReference);
        if (bitmap == null) dialog.Content = tiles;
        else
        {
            dialog.Content = new TabControl
            {
                Items =
                {
                    new TabItem { Header = "地图原图", Content = new Image { Source = bitmap, Stretch = Stretch.Uniform } },
                    new TabItem { Header = "部署区域", Content = tiles }
                }
            };
        }
        dialog.KeyDown += (_, key) => { if (key.Key == Key.Escape) dialog.Close(); };
        await dialog.ShowDialog(this);
    }

    private Avalonia.Media.Imaging.Bitmap? ReadReference(string path)
    {
        if (!File.Exists(path)) return null;
        try { return new Avalonia.Media.Imaging.Bitmap(path); }
        catch (Exception error)
        {
            AppendLog("地图预览", $"原图无法读取，显示部署区域 · {error.Message}");
            return null;
        }
    }

    private void PreviewTemplateSlot(object? sender, PointerEventArgs e)
    {
        if (sender is Button { DataContext: BoardSlot slot })
            _simulator.PreviewMapTemplate(slot);
    }

    private void LeaveTemplateBoard(object? sender, PointerEventArgs e) => _simulator.ClearMapTemplatePreview();

    private void UnlinkTemplate(object? sender, RoutedEventArgs e) => _simulator.StopTemplateFollow();

    private void CancelMapTemplatePlacement(object? sender, RoutedEventArgs e) => _simulator.CancelMapTemplatePlacement();

    private async void PreviewPlacement(object? sender, RoutedEventArgs e)
    {
        var dialog = Dialog("站位与叠层预览", 1220, 710);
        dialog.MinWidth = 940;
        dialog.MinHeight = 515;
        var preview = new PlacementPreview();
        preview.Attach(_simulator);
        dialog.Content = preview;
        await dialog.ShowDialog(this);
    }

    private async void ViewStackDetails(object? sender, RoutedEventArgs e)
    {
        var dialog = Dialog("本回合叠层明细", 680, 420);
        dialog.Content = new TextBox
        {
            Text = string.IsNullOrEmpty(_simulator.StackDetails) ? "暂无可显示的效果" : _simulator.StackDetails,
            Margin = new Thickness(10), TextWrapping = TextWrapping.Wrap, IsReadOnly = true,
            AcceptsReturn = true
        };
        await dialog.ShowDialog(this);
    }

    private static SukiWindow Dialog(string title, int width, int height) => new()
    {
        Title = title, Width = width, Height = height, WindowStartupLocation = WindowStartupLocation.CenterOwner,
        CanPin = false, CanFullScreen = false
    };

    private async void CreateTemplate(object? sender, RoutedEventArgs e)
    {
        if (!_simulator.HasLineup || _simulator.ChoosingFacing) return;
        var dialog = Dialog("新建模板", 410, 195);
        dialog.CanResize = false;
        var name = new TextBox { PlaceholderText = "模板名称", MaxLength = 40 };
        var save = new Button { Content = "创建", IsDefault = true, IsEnabled = false };
        var cancel = new Button { Content = "取消", IsCancel = true };
        name.TextChanged += (_, _) => save.IsEnabled = !string.IsNullOrWhiteSpace(name.Text);
        save.Click += (_, _) => dialog.Close(name.Text?.Trim());
        cancel.Click += (_, _) => dialog.Close();
        dialog.Opened += (_, _) => name.Focus();
        dialog.Content = new StackPanel
        {
            Margin = new Thickness(14), Spacing = 10,
            Children = { new TextBlock { Text = _simulator.Board.Name + " · " + _simulator.BoardCount + " · 创建新 ID" },
                name, new WrapPanel { ItemSpacing = 8, Children = { save, cancel } } }
        };
        if (await dialog.ShowDialog<string?>(this) is { } title)
            _simulator.SaveTemplate(title);
    }

    private async void ManageTemplate(object? sender, RoutedEventArgs e)
    {
        if (_simulator.SelectedLineup is not { } item) return;
        var dialog = Dialog("管理模板", 548, 444);
        var name = new TextBox { Text = item.Name, MaxLength = 40 };
        var rename = new Button { Content = "重命名" };
        var update = new Button { Content = "用当前棋盘更新", IsEnabled = _simulator.HasLineup && !_simulator.ChoosingFacing };
        var place = new Button { Content = "手动放置", IsVisible = _simulator.IsFullMap,
            IsEnabled = _simulator.CanStartMapTemplatePlacement };
        var remove = new Button { Content = "删除模板" };
        var cancel = new Button { Content = "取消", IsCancel = true };
        string Group(bool bench)
        {
            var names = item.Slots.Where(s => s.Bench == bench).Select(s =>
                (_simulator.FindOperator(s.OperatorId)?.Name ?? s.OperatorId) + (s.Elite ? "★" : ""));
            return names.Any() ? string.Join("、", names) : "无";
        }
        var maps = _simulator.Boards.Where(b => b.Id != "simple" && item.Maps?.ContainsKey(b.Id) == true)
            .Select(b => b.Name).ToArray();
        TextBlock Line(string text) => new() { Text = text, TextWrapping = TextWrapping.Wrap };
        var actions = new WrapPanel { ItemSpacing = 7, LineSpacing = 6, Children = { update, place, remove, cancel } };
        var message = Line("更新会同步阵容和备战席，保留其他地图的对应站位。手动放置可旋转、翻转并追加到当前棋盘。");
        void Confirm(string text, string action)
        {
            message.Text = text;
            var confirm = new Button { Content = "确认" + action };
            confirm.Click += (_, _) => dialog.Close(action);
            actions.Children.Clear();
            actions.Children.Add(confirm);
            actions.Children.Add(cancel);
            rename.IsEnabled = name.IsEnabled = false;
        }
        name.TextChanged += (_, _) => rename.IsEnabled = !string.IsNullOrWhiteSpace(name.Text);
        rename.Click += (_, _) => dialog.Close("重命名");
        update.Click += (_, _) => Confirm($"使用{_simulator.Board.Name}的当前阵容（{_simulator.BoardCount}）更新「{item.Label}」？", "更新");
        remove.Click += (_, _) => Confirm($"删除「{item.Label}」及全部关联站位？", "删除");
        place.Click += (_, _) => dialog.Close("放置");
        cancel.Click += (_, _) => dialog.Close();
        dialog.Content = new ScrollViewer { Content = new StackPanel
        {
            Margin = new Thickness(18), Spacing = 12,
            Children = {
                new SelectableTextBlock { Text = $"ID  {item.Id}" },
                new StackPanel { Orientation = Avalonia.Layout.Orientation.Horizontal, Spacing = 8,
                    Children = { name, rename } },
                Line("上场  " + Group(false)), Line("备战席  " + Group(true)),
                Line("专属站位  " + (maps.Length == 0 ? "尚未保存" : string.Join("、", maps))),
                message, actions
            }
        }};
        name.Width = 350;
        switch (await dialog.ShowDialog<string?>(this))
        {
            case "重命名": _simulator.RenameTemplate(item, name.Text ?? ""); break;
            case "更新": _simulator.SaveTemplate(item.Name, item); break;
            case "删除": _simulator.DeleteTemplate(item); break;
            case "放置": WorkspaceTabs.SelectedIndex = 0; ResetDrag(); _simulator.StartMapTemplatePlacement(); break;
        }
    }

    private void ToggleMode(object? sender, RoutedEventArgs e) => _simulator.ToggleMode();

    private async void ToggleHighlight(object? sender, RoutedEventArgs e)
    {
        if (sender is not ToggleButton toggle || !IsLoaded)
            return;
        if (toggle.IsChecked == true)
        {
            _simulator.ShopStatus = "正在读取游戏商店…";
            AppendLog("商店高亮", $"正在启动 · {SettingsPage.Selected.Name}");
        }
        else
        {
            _simulator.ShopStatus = "";
            AppendLog("商店高亮", "已关闭");
        }
        await UpdateHighlightAsync();
    }

    private async Task UpdateHighlightAsync()
    {
        var enabled = HighlightButton.IsChecked == true;
        try
        {
            await _capture.SetHighlightAsync(SettingsPage.Selected.Id,
                enabled ? _simulator.HighlightTargets(SettingsPage.SelectedHighlightScope.Id) : [], enabled);
        }
        catch (Exception error)
        {
            HighlightButton.IsChecked = false;
            _simulator.ShopStatus = error.Message;
            AppendLog("商店高亮", error.Message);
        }
    }

    private void SetupTray()
    {
        if (_tray is not null || Icon == null)
            return;
        var show = new NativeMenuItem("显示工作台");
        var exit = new NativeMenuItem("退出");
        show.Click += (_, _) => RestoreFromTray();
        exit.Click += (_, _) => Close();
        var menu = new NativeMenu();
        menu.Items.Add(show);
        menu.Items.Add(exit);
        _tray = new TrayIcon { Icon = Icon, ToolTipText = "StrongholdAssistant", Menu = menu, IsVisible = true };
        _tray.Clicked += (_, _) => RestoreFromTray();
        PropertyChanged += (_, args) =>
        {
            if (args.Property == WindowStateProperty && WindowState == WindowState.Minimized && SettingsPage.TrayEnabled)
                Hide();
        };
    }

    private void RestoreFromTray()
    {
        Show();
        WindowState = WindowState.Normal;
        Activate();
    }

    private void ZoomMap(object? sender, RoutedEventArgs e)
    {
        if (sender is Button { Tag: string direction })
        {
            _zoom = Math.Clamp(direction == "in" ? _zoom * 1.15 : _zoom / 1.15, 0.6, 2.25);
            FitBoardSurface();
        }
    }

    private void ResizeBoard(object? sender, SizeChangedEventArgs e) => FitBoardSurface();

    private void FitBoardSurface()
    {
        if (BoardSurface == null || BoardScroll == null || BoardScroll.Bounds.Width <= 0)
            return;
        var columns = _simulator.Columns;
        var rows = Math.Max(1, _simulator.Slots.Count / columns);
        var maxWidth = Math.Max(1, BoardScroll.Bounds.Width - 8) / columns;
        var maxHeight = Math.Max(1, BoardScroll.Bounds.Height - 6) / rows;
        var cell = Math.Max(32, Math.Floor(Math.Min(maxWidth, maxHeight) * _zoom));
        BoardSurface.Width = columns * (_simulator.IsSimple ? Math.Min(103, Math.Floor(maxWidth)) : cell);
        BoardSurface.Height = rows * (_simulator.IsSimple ? Math.Clamp(Math.Floor(maxHeight), 36, 91) : cell);
        DrawDirectionGuide();
    }
    private async void RetryCatalog(object? sender, RoutedEventArgs e) => await LoadWorkbenchAsync();
    private async Task LoadWorkbenchAsync()
    {
        AppendLog("工作台", "正在加载干员和地图");
        await _simulator.LoadAsync();
        if (_simulator.Catalog is { } catalog)
        {
            AppendLog("工作台", $"已加载 {catalog.Operators.Length} 名干员、{catalog.Maps.Length} 张地图");
            RecommendationPage.AttachCatalog(catalog, _simulator);
            await OpeningPage.InitializeCatalogAsync(catalog, _simulator, SettingsPage);
            SettingsPage.AttachCatalog(catalog, _simulator);
            ScenePage.Attach(_simulator, SettingsPage);
            if (WorkspaceTabs.SelectedIndex == 2)
                _ = RecommendationPage.LoadAsync(OpeningPage.RecommendationContext);
        }
        else
            AppendLog("工作台", _simulator.Error);
    }
}
