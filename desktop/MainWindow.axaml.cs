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
        BindTaskbarIcon();
        DataContext = _simulator;
        BindCoach();
        SettingsPage.CaptureService = _capture;
        SettingsPage.ManageTemplateButton.Click += ManageTemplate;
        OpeningPage.PrepareRecommendations = RecommendationPage.PrepareCards;
        BindCompanion();
        BindReverse();
        ScenePage.Monitor.ShopChanged += () => Avalonia.Threading.Dispatcher.UIThread.Post(async () =>
        {
            if (_closed || SettingsPage.PreviewShop || HighlightButton.IsChecked != true) return;
            try { await _capture.NotifyShopAsync(ScenePage.Monitor.HighlightOffers); }
            catch (Exception ex) { AppendLog("商店高亮", ex.Message); }
        });
        _capture.RoundChanged += round =>
        {
            if (ScenePage.Monitor.Progress.Round > 0 && companionTimer.IsEnabled) return;
            VisualRound(round);
            _simulator.SetConditions(_simulator.Conditions with { Turn = round });
            _simulator.SetRound(round);
            AppendLog("回合识别", $"第 {round} 回合");
        };
        _capture.StatusChanged += text => _simulator.ShopStatus = text;
        _capture.Stopped += reason =>
        {
            SettingsPage.PreviewShop = false;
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
                if (Environment.GetCommandLineArgs().Contains("--reverse-tools"))
                    WorkspaceTabs.SelectedItem = ToolsTab;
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
                if (!_closed && OperatingSystem.IsWindows() && !Npcap.Installed) await OfferNpcapAsync();
            }
            FitBoardSurface();
        };
        Closed += (_, _) =>
        {
            _closed = true;
            reverseRun?.Cancel();
            companionTimer.Stop();
            _tray?.Dispose();
            _capture.Dispose();
            SettingsPage.StopUpdates(!restartingElevated);
            SettingsPage.StopDiagnostics();
            OpeningPage.Dispose();
            ScenePage.Dispose();
            _simulator.Dispose();
        };
        BindBoardInteraction();
        BindRuntimeLog();
    }

    private async Task OfferNpcapAsync()
    {
        var dialog = Dialog("缺少 Npcap", 420, 190);
        var download = new Button { Content = "打开官方下载安装页" };
        var later = new Button { Content = "稍后" };
        var note = new TextBlock { Text = "实时阵容同步需要 Npcap。可稍后安装，截图识别仍可用。",
            TextWrapping = TextWrapping.Wrap };
        dialog.Content = new StackPanel { Margin = new Avalonia.Thickness(16), Spacing = 12,
            Children = { note, new WrapPanel { ItemSpacing = 8, Children = { download, later } } } };
        later.Click += (_, _) => dialog.Close();
        download.Click += (_, _) =>
        {
            try
            {
                System.Diagnostics.Process.Start(new System.Diagnostics.ProcessStartInfo("https://npcap.com/#download")
                    { UseShellExecute = true });
                dialog.Close();
            }
            catch (Exception ex)
            {
                note.Text = "无法打开浏览器，可访问 https://npcap.com/#download";
                AppendLog("Npcap", ex.Message);
            }
        };
        await dialog.ShowDialog(this);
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
        WorkspaceTabs.SelectedItem = PlannerTab;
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

    private void CreateTemplate(object? sender, RoutedEventArgs e)
    {
        ResetDrag();
        _simulator.Clear();
    }

    private void ChooseTemplate(object? sender, SelectionChangedEventArgs e)
    {
        if (sender is ComboBox { SelectedItem: SavedLineup item } && item.Id != _simulator.CurrentId)
        {
            ResetDrag();
            _simulator.SelectTemplate(item);
        }
    }

    private async Task SaveRosterAsync()
    {
        if (!_simulator.CanSaveRoster)
        {
            _simulator.Notice = _simulator.ChoosingFacing ? "请先确认朝向" : "请先放置干员";
            return;
        }
        var current = _simulator.SelectedLineup;
        var title = current?.Name ?? await RequestName(this, "保存新阵容", "");
        if (title == null || !_simulator.SaveTemplate(title)) return;
        SaveHint.Text = "已保存";
        await Task.Delay(1400);
        SaveHint.Text = "Ctrl+S 保存";
    }

    private static Task<string?> RequestName(Window owner, string title, string initial)
    {
        var dialog = Dialog(title, 410, 160);
        dialog.CanResize = false;
        var name = new TextBox { PlaceholderText = "阵容名称", MaxLength = 40, Text = initial };
        var save = new Button { Content = "保存", IsDefault = true, IsEnabled = initial.Length > 0 };
        var cancel = new Button { Content = "取消", IsCancel = true };
        name.TextChanged += (_, _) => save.IsEnabled = !string.IsNullOrWhiteSpace(name.Text);
        save.Click += (_, _) => dialog.Close(name.Text?.Trim());
        cancel.Click += (_, _) => dialog.Close();
        dialog.Opened += (_, _) => { name.Focus(); name.SelectAll(); };
        dialog.Content = new StackPanel
        {
            Margin = new Thickness(14), Spacing = 10,
            Children = { name, new WrapPanel { ItemSpacing = 8, Children = { save, cancel } } }
        };
        return dialog.ShowDialog<string?>(owner);
    }

    private Control TemplatePortraits(SavedLineup lineup)
    {
        var portraits = new WrapPanel { ItemSpacing = 4, LineSpacing = 4 };
        foreach (var slot in lineup.Slots.Where(s => !s.Bench).OrderBy(s => s.Index))
        {
            var op = _simulator.FindOperator(slot.OperatorId);
            var name = op?.Name ?? "未收录干员";
            var tile = new Border
            {
                Width = 38, Height = 38, CornerRadius = new CornerRadius(6), ClipToBounds = true,
                BorderThickness = new Thickness(2), BorderBrush = op?.RankColor ?? Brushes.SlateGray
            };
            if (op?.Portrait is { } portrait)
            {
                var image = new Image { Source = portrait, Stretch = Stretch.Uniform };
                RenderOptions.SetBitmapInterpolationMode(image, Avalonia.Media.Imaging.BitmapInterpolationMode.HighQuality);
                tile.Child = image;
            }
            else tile.Child = new TextBlock { Text = op == null || name.Length == 0 ? "?" : name[..1],
                HorizontalAlignment = Avalonia.Layout.HorizontalAlignment.Center,
                VerticalAlignment = Avalonia.Layout.VerticalAlignment.Center };
            ToolTip.SetTip(tile, slot.Elite ? $"{name} · 精锐" : name);
            portraits.Children.Add(tile);
        }
        return portraits.Children.Count > 0 ? portraits : new TextBlock
            { Text = "暂无场上干员", VerticalAlignment = Avalonia.Layout.VerticalAlignment.Center };
    }

    private async void ManageTemplate(object? sender, RoutedEventArgs e)
    {
        var dialog = Dialog("管理模板", 900, 500);
        dialog.MinWidth = 800;
        var list = new StackPanel { Spacing = 6 };
        var message = new TextBlock { TextWrapping = TextWrapping.Wrap };
        Grid Row(Control portraits, Control name, Control actions)
        {
            Grid.SetColumn(name, 1);
            Grid.SetColumn(actions, 2);
            return new Grid
            {
                ColumnDefinitions = new ColumnDefinitions("2*,*,258"), ColumnSpacing = 10,
                Children = { portraits, name, actions }
            };
        }
        TextBlock Header(string text) => new() { Text = text, FontWeight = FontWeight.SemiBold };
        var panel = new Grid { RowDefinitions = new RowDefinitions("Auto,*,Auto"),
            Margin = new Thickness(16), RowSpacing = 10 };
        var scroll = new ScrollViewer { Content = list };
        Grid.SetRow(scroll, 1);
        Grid.SetRow(message, 2);
        var header = Row(Header("场上干员"), Header("名称"), Header("操作"));
        header.HorizontalAlignment = Avalonia.Layout.HorizontalAlignment.Left;
        list.SizeChanged += (_, e) => header.Width = e.NewSize.Width;
        panel.Children.Add(header);
        panel.Children.Add(scroll);
        panel.Children.Add(message);
        dialog.Content = panel;
        void Refresh(bool success)
        {
            message.Text = success ? "" : _simulator.Notice;
            list.Children.Clear();
            if (_simulator.SavedLineups.Count == 0)
                list.Children.Add(new TextBlock { Text = "暂无模板。在棋盘放置干员后，按 Ctrl+S 保存。" });
            foreach (var item in _simulator.SavedLineups)
            {
                var copy = new Button { Content = "拷贝" };
                var rename = new Button { Content = "重命名" };
                var delete = new Button { Content = "删除" };
                var actions = new StackPanel { Orientation = Avalonia.Layout.Orientation.Horizontal,
                    VerticalAlignment = Avalonia.Layout.VerticalAlignment.Center,
                    Spacing = 6, Children = { copy, rename, delete } };
                copy.Click += (_, _) => Refresh(_simulator.CopyTemplate(item));
                rename.Click += async (_, _) =>
                {
                    if (await RequestName(dialog, "重命名阵容", item.Name) is { } name)
                        Refresh(_simulator.RenameTemplate(item, name));
                };
                delete.Click += (_, _) =>
                {
                    var confirm = new Button { Content = "确认删除" };
                    var cancel = new Button { Content = "取消" };
                    confirm.Click += (_, _) => Refresh(_simulator.DeleteTemplate(item));
                    cancel.Click += (_, _) => Refresh(true);
                    actions.Children.Clear();
                    actions.Children.Add(confirm);
                    actions.Children.Add(cancel);
                };
                var label = new TextBlock { Text = item.Name, TextTrimming = TextTrimming.CharacterEllipsis,
                    VerticalAlignment = Avalonia.Layout.VerticalAlignment.Center };
                ToolTip.SetTip(label, item.Name);
                list.Children.Add(Row(TemplatePortraits(item), label, actions));
            }
        }
        Refresh(true);
        await dialog.ShowDialog(this);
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
        if (_closed) return;
        var preview = SettingsPage.PreviewShop;
        var enabled = preview || HighlightButton.IsChecked == true;
        try
        {
            await _capture.SetHighlightAsync(SettingsPage.Selected.Id,
                enabled && !preview ? _simulator.HighlightTargets(SettingsPage.SelectedHighlightScope.Id) : [], enabled,
                SettingsPage.HighlightMode == 1, enabled ? ScenePage.Monitor.HighlightOffers : null,
                SettingsPage.ShopScale, SettingsPage.ShopOffsetX, SettingsPage.ShopOffsetY, preview);
        }
        catch (Exception error)
        {
            SettingsPage.PreviewShop = false;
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
            CompanionButton.IsEnabled = true;
            if (WorkspaceTabs.SelectedItem == LibraryTab)
                _ = RecommendationPage.LoadAsync(OpeningPage.RecommendationContext);
        }
        else
            AppendLog("工作台", _simulator.Error);
    }
}
