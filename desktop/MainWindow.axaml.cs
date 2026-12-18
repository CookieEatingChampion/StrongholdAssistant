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
                _simulator.LoadSavedMapTemplates();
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

    private void PreviewMap(object? sender, PointerEventArgs e) => _simulator.LoadMapImage();

    private void PreviewTemplateSlot(object? sender, PointerEventArgs e)
    {
        if (sender is Button { DataContext: BoardSlot slot })
            _simulator.PreviewMapTemplate(slot);
    }

    private void LeaveTemplateBoard(object? sender, PointerEventArgs e) => _simulator.ClearMapTemplatePreview();

    private async void SaveMapTemplate(object? sender, RoutedEventArgs e)
    {
        if (!_simulator.HasMapUnits)
            return;
        var dialog = Dialog("保存地图模板", 350, 162);
        dialog.CanResize = false;
        var name = new TextBox { PlaceholderText = "模板名称", MaxLength = 40 };
        var save = new Button { Content = "保存", IsDefault = true, IsEnabled = false };
        var cancel = new Button { Content = "取消", IsCancel = true };
        name.TextChanged += (_, _) => save.IsEnabled = !string.IsNullOrWhiteSpace(name.Text);
        save.Click += (_, _) => dialog.Close(name.Text?.Trim());
        cancel.Click += (_, _) => dialog.Close();
        dialog.Opened += (_, _) => name.Focus();
        dialog.Content = new StackPanel
        {
            Margin = new Thickness(14), Spacing = 12,
            Children = { name, new WrapPanel { ItemSpacing = 8, Children = { save, cancel } } }
        };
        if (await dialog.ShowDialog<string?>(this) is { } title &&
            _simulator.SaveMapTemplate(title) && sender is Button button)
        {
            button.Content = "保存成功";
            await Task.Delay(1600);
            button.Content = "保存模板";
        }
    }

    private void StartMapTemplatePlacement(object? sender, RoutedEventArgs e)
    {
        ResetDrag();
        _simulator.StartMapTemplatePlacement();
    }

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

    private async void SaveLineup(object? sender, RoutedEventArgs e)
    {
        if (!_simulator.IsSimple || !_simulator.HasLineup)
            return;

        var dialog = Dialog("保存阵容", 350, 162);
        dialog.CanResize = false;
        var name = new TextBox { PlaceholderText = "阵容名称", MaxLength = 40 };
        var save = new Button { Content = "保存", IsDefault = true, IsEnabled = false };
        var cancel = new Button { Content = "取消", IsCancel = true };
        name.TextChanged += (_, _) => save.IsEnabled = !string.IsNullOrWhiteSpace(name.Text);
        save.Click += (_, _) => dialog.Close(name.Text?.Trim());
        cancel.Click += (_, _) => dialog.Close();
        dialog.Opened += (_, _) => name.Focus();
        dialog.Content = new StackPanel
        {
            Margin = new Thickness(14), Spacing = 12,
            Children = { name, new WrapPanel { ItemSpacing = 8, Children = { save, cancel } } }
        };

        if (await dialog.ShowDialog<string?>(this) is { } title)
            _simulator.SaveLineup(title);
    }

    private void ApplySavedLineup(object? sender, RoutedEventArgs e) => _simulator.ApplySavedLineup();
    private void ClearBoard(object? sender, RoutedEventArgs e) => _simulator.Clear();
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
