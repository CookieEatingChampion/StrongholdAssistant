using System.Collections.ObjectModel;
using System.Text;
using Avalonia.Controls.Primitives;
using Avalonia.Interactivity;
using Avalonia.Threading;

namespace StrongholdAssistant.Desktop;

internal sealed record RuntimeLogEntry(string Heading, string Message);

public sealed partial class MainWindow
{
    private const int LogCapacity = 200;
    private readonly ObservableCollection<RuntimeLogEntry> _runtimeLog = [];
    private readonly ObservableCollection<RuntimeLogEntry> _detailLog = [];
    private bool _connectionShown;
    private static readonly object FileLogLock = new();
    private bool _logClosed;

    private void BindRuntimeLog()
    {
        LogEntries.ItemsSource = _runtimeLog;
        _simulator.PropertyChanged += (_, args) =>
        {
            if (args.PropertyName == nameof(SimulatorViewModel.Notice))
                AppendLog("阵容模拟", _simulator.Notice);
        };
        GameBridge.Diagnostic += CaptureDiagnostic;
        _capture.StatusChanged += text => AppendLog("商店高亮", text);
        _capture.ShopRecognized += text => AppendLog("商店高亮", text);
        OpeningPage.PropertyChanged += (_, args) =>
        {
            if (args.PropertyName == nameof(OpeningView.Status))
                AppendLog("开局分析", OpeningPage.Status);
        };
        SettingsPage.PropertyChanged += (_, args) =>
        {
            if (args.PropertyName == nameof(SettingsView.Status))
                AppendLog("设置", SettingsPage.Status);
            if (args.PropertyName == nameof(SettingsView.UpdateStatus))
                AppendLog("应用更新", SettingsPage.UpdateStatus);
        };
        Closed += (_, _) =>
        {
            _logClosed = true;
            GameBridge.Diagnostic -= CaptureDiagnostic;
        };
        AppendLog("工作台", "程序已启动");
    }

    private void CaptureDiagnostic(string text) => AppendLog("截图连接", text);

    private void AppendLog(string source, string text)
    {
        if (string.IsNullOrWhiteSpace(text))
            return;
        if (!Dispatcher.UIThread.CheckAccess())
        {
            Dispatcher.UIThread.Post(() => AppendLog(source, text));
            return;
        }
        if (_logClosed)
            return;

        var now = DateTime.Now;
        var message = text.Trim();
        WriteFileLog(now, source, message);
        if (!ShowInPanel(source, message))
            return;

        bool detail = source is "开局解析" or "禁用同步";
        var entries = detail ? _detailLog : _runtimeLog;
        entries.Add(new($"{now:HH:mm:ss}  {source}", message));
        if (entries.Count > LogCapacity)
            entries.RemoveAt(0);
        if (LogPanel.IsVisible && ReferenceEquals(LogEntries.ItemsSource, entries))
            Dispatcher.UIThread.Post(LogScroll.ScrollToEnd, DispatcherPriority.Background);
    }

    private bool ShowInPanel(string source, string message)
    {
        if (source == "应用更新")
            return message.StartsWith("发现") || message.Contains("已校验") ||
                   message.Contains("失败") || message.Contains("安装完成");
        if (source is "回合识别" or "阵容模拟" or "开局解析" or "禁用同步" or "本局") return true;
        if (source == "商店高亮")
            return message.StartsWith("商店已识别", StringComparison.Ordinal) ||
                   message.StartsWith("高亮截图失败", StringComparison.Ordinal) ||
                   message.StartsWith("商店文字识别失败", StringComparison.Ordinal);
        if (source == "启动预加载")
        {
            if (message.StartsWith("已连接", StringComparison.Ordinal))
            {
                if (_connectionShown) return false;
                _connectionShown = true;
                return true;
            }
            return message.StartsWith("OCR", StringComparison.Ordinal) ||
                   message.Contains("失败", StringComparison.Ordinal) ||
                   message.Contains("不可用", StringComparison.Ordinal);
        }
        if (source == "设置" && (message.StartsWith("截图失败") || message.StartsWith("截图成功"))) return true;
        if (source == "截图连接" && (message.StartsWith("PC 游戏窗口已连接") || message.StartsWith("PC 切换失败"))) return true;
        if (source == "截图连接" && message.Contains("已连接", StringComparison.Ordinal))
        {
            if (_connectionShown) return false;
            _connectionShown = true;
            return true;
        }
        return source == "工作台" && message == "程序已启动";
    }

    private static void WriteFileLog(DateTime now, string source, string message)
    {
        try
        {
            lock (FileLogLock)
            {
                var directory = Path.Combine(GameBridge.ConfigDirectory, "logs", now.ToString("yyyy-MM-dd"));
                Directory.CreateDirectory(directory);
                File.AppendAllText(Path.Combine(directory, "log.txt"),
                    $"{now:yyyy-MM-dd HH:mm:ss.fff} [{source}] {message}{Environment.NewLine}",
                    Encoding.UTF8);
            }
        }
        catch (IOException) { }
        catch (UnauthorizedAccessException) { }
    }

    private void ToggleLogPanel(object? sender, RoutedEventArgs e)
    {
        if (!IsLoaded || sender is not ToggleButton toggle)
            return;
        MinWidth = toggle.IsChecked == true ? 1152 : 920;
        if (toggle.IsChecked == true)
            Dispatcher.UIThread.Post(LogScroll.ScrollToEnd, DispatcherPriority.Background);
    }

    private void SwitchLogDetail(object? sender, RoutedEventArgs e)
    {
        if (LogEntries == null || sender is not ToggleButton toggle) return;
        LogEntries.ItemsSource = toggle.IsChecked == true ? _detailLog : _runtimeLog;
        Dispatcher.UIThread.Post(LogScroll.ScrollToEnd, DispatcherPriority.Background);
    }

    private void ClearRuntimeLog(object? sender, RoutedEventArgs e)
    {
        _runtimeLog.Clear();
        _detailLog.Clear();
    }
}
