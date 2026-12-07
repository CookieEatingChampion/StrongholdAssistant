using System.Collections.ObjectModel;
using Avalonia.Controls.Primitives;
using Avalonia.Interactivity;
using Avalonia.Threading;

namespace StrongholdAssistant.Desktop;

internal sealed record RuntimeLogEntry(string Heading, string Message);

public sealed partial class MainWindow
{
    private const int LogCapacity = 200;
    private readonly ObservableCollection<RuntimeLogEntry> _runtimeLog = [];
    private bool _logClosed;

    private void BindRuntimeLog()
    {
        LogEntries.ItemsSource = _runtimeLog;
        GameBridge.Diagnostic += CaptureDiagnostic;
        _capture.StatusChanged += text => AppendLog("商店高亮", text);
        OpeningPage.PropertyChanged += (_, args) =>
        {
            if (args.PropertyName == nameof(OpeningView.Status))
                AppendLog("开局分析", OpeningPage.Status);
        };
        SettingsPage.PropertyChanged += (_, args) =>
        {
            if (args.PropertyName == nameof(SettingsView.Status))
                AppendLog("设置", SettingsPage.Status);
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

        _runtimeLog.Add(new($"{DateTime.Now:HH:mm:ss}  {source}", text.Trim()));
        if (_runtimeLog.Count > LogCapacity)
            _runtimeLog.RemoveAt(0);
        if (LogPanel.IsVisible)
            Dispatcher.UIThread.Post(LogScroll.ScrollToEnd, DispatcherPriority.Background);
    }

    private void ToggleLogPanel(object? sender, RoutedEventArgs e)
    {
        if (!IsLoaded || sender is not ToggleButton toggle)
            return;
        MinWidth = toggle.IsChecked == true ? 1152 : 920;
        if (toggle.IsChecked == true)
            Dispatcher.UIThread.Post(LogScroll.ScrollToEnd, DispatcherPriority.Background);
    }

    private void ClearRuntimeLog(object? sender, RoutedEventArgs e) => _runtimeLog.Clear();
}
