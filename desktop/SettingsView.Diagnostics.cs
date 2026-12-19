using System.Text.Encodings.Web;
using System.Text.Json;
using System.Text.RegularExpressions;
using Avalonia;
using Avalonia.Controls;
using Avalonia.Input.Platform;
using Avalonia.Interactivity;
using Avalonia.Media;
using Avalonia.Media.Imaging;
using SukiUI.Controls;

namespace StrongholdAssistant.Desktop;

public sealed partial class SettingsView
{
    private readonly DiagnosticHost _host = new();
    private DiagnosticSample? _testSample;
    private string _address = DiagnosticTransport.Local, _uploadKey = "", _alias = "";
    private CancellationTokenSource? _retry;
    private static readonly JsonSerializerOptions PreviewOptions = new(JsonSerializerDefaults.Web)
        { WriteIndented = true, Encoder = JavaScriptEncoder.UnsafeRelaxedJsonEscaping };

    internal DiagnosticSource RequestedSource() => new(Selected.Id, IsPc ? PcMethod.Id : "ADB", "unknown");

    internal void StopDiagnostics()
    {
        _retry?.Cancel();
        _host.Dispose();
    }

    private async void OpenDiagnostics(object? sender, RoutedEventArgs e)
    {
        HostButton.IsEnabled = false;
        try
        {
            await _host.Open();
            DiagnosticStatus.Text = $"已启动 · {DiagnosticTransport.Local} · 关闭助手后停止";
        }
        catch (Exception ex) { DiagnosticStatus.Text = ex.Message; }
        finally { HostButton.IsEnabled = true; }
    }

    private void StopHost(object? sender, RoutedEventArgs e)
    {
        _host.Dispose();
        DiagnosticStatus.Text = "本机接收已关闭";
    }

    private async void CopyUploadKey(object? sender, RoutedEventArgs e)
    {
        try
        {
            if (_host.UploadKey is not { } key || TopLevel.GetTopLevel(this)?.Clipboard is not { } clipboard)
                throw new InvalidOperationException("请先启动本机后台");
            await clipboard.SetTextAsync(key);
            DiagnosticStatus.Text = "已复制上传密钥，仅分享给测试者";
        }
        catch (Exception ex) { DiagnosticStatus.Text = ex.Message; }
    }

    private void TestReport(object? sender, RoutedEventArgs e) => Report(_testSample);
    private void PlacementReport(object? sender, RoutedEventArgs e)
    {
        if (_simulator?.PlacementSample is { } sample) Report(sample);
        else DiagnosticStatus.Text = "请先生成一次站位";
    }
    private void QueueReport(object? sender, RoutedEventArgs e) => Report(null);

    private static string RecentLog()
    {
        var path = Path.Combine(GameBridge.ConfigDirectory, "logs", DateTime.Now.ToString("yyyy-MM-dd"), "log.txt");
        if (!File.Exists(path)) return "";
        var lines = File.ReadLines(path).TakeLast(80).Select(line => line[..Math.Min(line.Length, 600)]);
        var text = string.Join("\n", lines);
        text = Regex.Replace(text, @"(?i)(?:[a-z]:\\|https?://)\S+|\b(?:\d{1,3}\.){3}\d{1,3}\b", "[地址]");
        return Regex.Replace(text, @"(?im)(token|authorization|password|secret|bearer|密钥).*", "[敏感字段]");
    }

    internal async void Report(DiagnosticSample? sample, Window? caller = null)
    {
        if ((caller ?? TopLevel.GetTopLevel(this)) is not Window owner) return;
        try
        {
            using var bitmap = sample?.Image is { } bytes ? new Bitmap(new MemoryStream(bytes)) : null;
            var panel = new StackPanel { Margin = new Thickness(16), Spacing = 9 };
            var dialog = new SukiWindow { Title = "上传诊断数据", Width = 720, Height = sample == null ? 420 : 740,
                WindowStartupLocation = WindowStartupLocation.CenterOwner, Content = new ScrollViewer { Content = panel } };
            var address = new TextBox { Text = _address, PlaceholderText = "接收端 HTTPS 地址（不含 /submit）" };
            var key = new TextBox { Text = _uploadKey, PasswordChar = '●', PlaceholderText = "上传密钥（仅本次运行保留，本机后台可留空）" };
            var status = new TextBlock { TextWrapping = TextWrapping.Wrap };
            panel.Children.Add(new TextBlock { Text = "接收地址与上传密钥 · 仅发送你确认的数据" });
            panel.Children.Add(address);
            panel.Children.Add(key);
            var note = new TextBox { PlaceholderText = "问题描述（可选）", MaxLength = 800 };
            var alias = new TextBox { PlaceholderText = "测试机代号（可选）", Text = _alias, MaxLength = 36, Width = 220 };
            var issue = new ComboBox { ItemsSource = new[] { "场面识别", "截图测试", "站位计算", "其他" }, SelectedItem = sample?.Issue };
            var image = new CheckBox { Content = "游戏截图", IsEnabled = bitmap != null };
            var result = new CheckBox { Content = "识别或计算结果", IsChecked = sample?.Result != null, IsEnabled = sample?.Result != null };
            var edits = new CheckBox { Content = "人工修正", IsEnabled = sample?.Edits?.Length > 0 };
            var log = new CheckBox { Content = "最近日志" };
            var preview = new TextBox { IsReadOnly = true, Height = 185, TextWrapping = TextWrapping.Wrap, AcceptsReturn = true };
            var picture = new Image { Source = bitmap, MaxHeight = 210, Stretch = Stretch.Uniform };
            var labels = new CheckBox { Content = $"提交勾选的留样供审核（{sample?.Labels?.Length ?? 0}）" };
            var logs = "";
            object Payload(bool includeBytes) => new
            {
                version = DesktopUpdate.CurrentVersion.ToString(3), sample!.Created, sample.Source,
                issue = issue.SelectedItem as string ?? sample.Issue, note = note.Text, alias = alias.Text,
                image = includeBytes && image.IsChecked == true ? sample.Image : null,
                result = result.IsChecked == true ? sample.Result : null,
                edits = edits.IsChecked == true ? sample.Edits : null,
                labels = labels.IsChecked == true ? sample.Labels : Array.Empty<ReviewedUnit>(),
                log = log.IsChecked == true ? logs : null
            };
            void Refresh()
            {
                picture.IsVisible = image.IsChecked == true;
                labels.IsEnabled = picture.IsVisible && result.IsChecked == true && sample?.Labels?.Length > 0;
                if (!labels.IsEnabled) labels.IsChecked = false;
                preview.Text = JsonSerializer.Serialize(Payload(false), PreviewOptions);
            }
            if (sample != null)
            {
                try { logs = RecentLog(); } catch (IOException) { log.IsEnabled = false; }
                panel.Children.Add(new TextBlock { Text = $"{sample.Created:MM-dd HH:mm:ss} · {sample.Source.Device} · 所选 {sample.Source.Requested} · 实际 {sample.Source.Actual} · {sample.Source.Width} × {sample.Source.Height}" });
                panel.Children.Add(new WrapPanel { ItemSpacing = 12, Children = { issue, alias } });
                panel.Children.Add(note);
                panel.Children.Add(new WrapPanel { ItemSpacing = 12, Children = { image, result, edits, log, labels } });
                panel.Children.Add(new TextBlock { Text = "请检查下方内容。截图单独预览，日志可能包含个人信息。留样需勾选截图和结果。", TextWrapping = TextWrapping.Wrap });
                panel.Children.Add(picture);
                panel.Children.Add(preview);
                foreach (var box in new[] { image, result, edits, log, labels }) box.IsCheckedChanged += (_, _) => Refresh();
                note.TextChanged += (_, _) => Refresh();
                alias.TextChanged += (_, _) => Refresh();
                issue.SelectionChanged += (_, _) => Refresh();
                Refresh();
            }
            var send = new Button { Content = sample == null ? "重试队列" : "确认上传并重试队列" };
            var close = new Button { Content = "关闭" };
            close.Click += (_, _) => dialog.Close();
            void Count()
            {
                try { status.Text = $"该地址待发 {DiagnosticTransport.Pending(DiagnosticTransport.Endpoint(address.Text ?? "")).Length} 条 · 失败后本机保留，自动重试两次"; }
                catch { status.Text = "请检查接收地址"; }
            }
            var discard = new Button { Content = "清空该地址队列", IsVisible = sample == null };
            var confirm = new CheckBox { Content = "确认删除待发记录", IsVisible = sample == null };
            discard.Click += async (_, _) =>
            {
                if (confirm.IsChecked != true) { status.Text = "请先勾选确认删除"; return; }
                try
                {
                    var endpoint = DiagnosticTransport.Endpoint(address.Text ?? "");
                    _retry?.Cancel();
                    await DiagnosticTransport.Discard(endpoint);
                    confirm.IsChecked = false;
                    Count();
                }
                catch (Exception ex) { status.Text = ex.Message; }
            };
            address.TextChanged += (_, _) => { if (address.Text != _address) key.Text = ""; confirm.IsChecked = false; Count(); };
            Count();
            panel.Children.Add(status);
            panel.Children.Add(new WrapPanel { ItemSpacing = 8, Children = { send, close, confirm, discard } });
            send.Click += async (_, _) =>
            {
                send.IsEnabled = false;
                try
                {
                    var endpoint = DiagnosticTransport.Endpoint(address.Text ?? "");
                    var secret = key.Text?.Trim() ?? "";
                    if (address.Text != _address && secret == _uploadKey) secret = "";
                    if (secret.Length == 0 && endpoint == DiagnosticTransport.Endpoint(DiagnosticTransport.Local))
                        secret = _host.UploadKey ?? "";
                    if (!Regex.IsMatch(secret, @"^[a-zA-Z0-9_-]{32,128}$")) throw new ArgumentException("请填写上传密钥或启动本机后台");
                    _address = address.Text!.Trim();
                    _uploadKey = endpoint == DiagnosticTransport.Endpoint(DiagnosticTransport.Local) ? "" : secret;
                    _alias = alias.Text ?? "";
                    if (sample != null)
                        await DiagnosticTransport.Enqueue(endpoint, JsonSerializer.SerializeToUtf8Bytes(Payload(true), PreviewOptions));
                    _retry?.Cancel();
                    _retry = new();
                    await Deliver(endpoint, secret, status, _retry.Token);
                    send.IsEnabled = DiagnosticTransport.Pending(endpoint).Length > 0;
                }
                catch (Exception ex) { status.Text = ex.Message; send.IsEnabled = true; }
            };
            await dialog.ShowDialog(owner);
        }
        catch (Exception ex) { DiagnosticStatus.Text = ex.Message; }
    }

    private async Task Deliver(Uri endpoint, string key, TextBlock status, CancellationToken cancel)
    {
        foreach (var delay in new[] { 0, 10, 60 })
        {
            await Task.Delay(TimeSpan.FromSeconds(delay), cancel);
            status.Text = "正在上传…";
            try
            {
                DiagnosticStatus.Text = status.Text = await DiagnosticTransport.Flush(endpoint, key, cancel);
                return;
            }
            catch (Exception ex) when (ex is HttpRequestException or TaskCanceledException or IOException or JsonException)
            {
                if (cancel.IsCancellationRequested) return;
                DiagnosticStatus.Text = status.Text = "连接失败，数据已保留 · " + (delay == 60 ? "请在设置中重试" : "稍后自动重试");
            }
        }
    }
}
