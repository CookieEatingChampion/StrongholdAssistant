using System.Text.Json;
using Avalonia.Controls;
using Avalonia.Interactivity;
using Avalonia.Threading;

namespace StrongholdAssistant.Desktop;

public sealed partial class SettingsView
{
    private sealed record Options(int Hours = 6, bool Download = true, bool InstallOnExit = false,
        string Source = "auto", string Proxy = "system");
    private UpdateCache _cache = new();
    private static string CachePath => Path.Combine(GameBridge.ConfigDirectory, "update-cache.json");
    public NamedChoice[] UpdateSources { get; } = [
        new("auto", "自动选择"), new("Pages", "GitHub Pages"), new("Release", "GitHub Release"), new("API", "GitHub API")];
    public NamedChoice UpdateSource
    {
        get => UpdateSources.FirstOrDefault(s => s.Id == _options.Source) ?? UpdateSources[0];
        set { if (value != null) SetOptions(_options with { Source = value.Id }); }
    }
    public string ProxyText { get; set; } = "system";
    public string NetworkDetail { get; private set; } = "";
    private void ApplyProxy(object? sender, RoutedEventArgs e)
    {
        var proxy = string.IsNullOrWhiteSpace(ProxyText) ? "system" : ProxyText.Trim();
        try
        {
            using var handler = DesktopUpdate.Handler(proxy);
            SetOptions(_options with { Proxy = proxy });
            if (_options.Proxy == proxy)
            {
                ProxyText = proxy;
                Changed(nameof(ProxyText));
                UpdateStatus = "检查和下载代理已保存";
            }
        }
        catch (ArgumentException error) { UpdateStatus = error.Message; }
    }
    private Options _options = new();
    private readonly DispatcherTimer _timer = new();
    private readonly CancellationTokenSource _lifetime = new();
    private CancellationTokenSource? _transfer;
    private DesktopRelease? _ready;
    private bool _started, _installing;
    private int _percent;
    private string _lastCheck = "";
    private static string OptionsFile => Path.Combine(GameBridge.ConfigDirectory, "updates.json");

    public NamedChoice[] Intervals { get; } = [
        new("0", "仅手动检查"), new("1", "每 1 小时"), new("6", "每 6 小时"),
        new("12", "每 12 小时"), new("24", "每天")];
    public NamedChoice Interval
    {
        get => Intervals.FirstOrDefault(i => i.Id == _options.Hours.ToString()) ?? Intervals[2];
        set { if (value != null) SetOptions(_options with { Hours = int.Parse(value.Id) }); }
    }
    public bool AutoDownload
    {
        get => _options.Download;
        set => SetOptions(_options with { Download = value, InstallOnExit = value && InstallOnExit });
    }
    public bool InstallOnExit
    {
        get => _options.InstallOnExit;
        set => SetOptions(_options with { InstallOnExit = value, Download = value || AutoDownload });
    }
    public bool Packaged => DesktopInstaller.Supported;
    public bool Downloading => _transfer != null;
    public bool HasUpdate => _availableUpdate != null;
    public bool CanDownload => Packaged && HasUpdate && _ready == null;
    public bool Ready => _ready != null;
    public int Percent { get => _percent; private set { _percent = value; Changed(nameof(Percent)); } }
    public string LastCheck { get => _lastCheck; private set { _lastCheck = value; Changed(nameof(LastCheck)); } }

    private void RefreshUpdateUi()
    {
        foreach (var name in new[] { nameof(Interval), nameof(AutoDownload), nameof(InstallOnExit),
            nameof(Downloading), nameof(HasUpdate), nameof(CanDownload), nameof(Ready), nameof(CanOpenUpdate),
            nameof(UpdateSource), nameof(NetworkDetail) })
            Changed(name);
    }

    private void SetOptions(Options value)
    {
        if (!_started || value == _options) return;
        try
        {
            Directory.CreateDirectory(GameBridge.ConfigDirectory);
            File.WriteAllText(OptionsFile + ".tmp", JsonSerializer.Serialize(value));
            File.Move(OptionsFile + ".tmp", OptionsFile, true);
            _options = value;
            Schedule();
        }
        catch (Exception e) { UpdateStatus = $"更新设置保存失败 · {e.Message}"; }
        RefreshUpdateUi();
    }

    internal void StartUpdates()
    {
        try
        {
            if (File.Exists(OptionsFile))
                _options = JsonSerializer.Deserialize<Options>(File.ReadAllText(OptionsFile)) ?? new();
            ProxyText = _options.Proxy;
            Changed(nameof(ProxyText));
            _cache = UpdateCache.Load(CachePath);
            if (_cache.Envelope != null)
            {
                try
                {
                    var cached = DesktopUpdate.Verify(_cache.Envelope);
                    if (cached.Version > DesktopUpdate.CurrentVersion) _availableUpdate = cached;
                    LastCheck = $"上次检查 {_cache.Checked.LocalDateTime:MM-dd HH:mm} · {_cache.LastSource}";
                    if (HasUpdate) UpdateStatus = $"缓存中有已验签版本 {cached.Tag}";
                }
                catch (Exception) { _cache = new(); }
            }
            if (Packaged && Directory.Exists(DesktopInstaller.Folder))
            {
                var result = Path.Combine(DesktopInstaller.Folder, "result.txt");
                if (File.Exists(result))
                {
                    UpdateStatus = File.ReadAllText(result);
                    File.Delete(result);
                }
                foreach (var dir in new DirectoryInfo(DesktopInstaller.Folder).EnumerateDirectories())
                    if (Guid.TryParseExact(dir.Name, "N", out _) && !dir.Attributes.HasFlag(FileAttributes.ReparsePoint)
                        && File.Exists(Path.Combine(dir.FullName, "completed")))
                        try { dir.Delete(true); } catch (IOException) { /* helper still exiting */ }
            }
        }
        catch (Exception e) { UpdateStatus = $"更新初始化失败 · {e.Message}"; }
        _started = true;
        RefreshUpdateUi();
        _timer.Tick += (_, _) => _ = CheckAsync(true);
        Schedule();
    }

    private void Schedule()
    {
        _timer.Stop();
        if (!Packaged || Interval.Id == "0" || _lifetime.IsCancellationRequested || CheckingUpdate) return;
        var remaining = _cache.Next(int.Parse(Interval.Id)) - DateTimeOffset.UtcNow;
        _timer.Interval = remaining <= TimeSpan.Zero ? TimeSpan.FromSeconds(1) :
            remaining > TimeSpan.FromDays(1) ? TimeSpan.FromDays(1) : remaining;
        _timer.Start();
    }

    internal void StopUpdates(bool allowInstall = true)
    {
        _timer.Stop();
        _lifetime.Cancel();
        if (allowInstall && !_installing && InstallOnExit && Ready) LaunchInstaller(false);
    }

    private async void CheckUpdate(object? sender, RoutedEventArgs e) => await CheckAsync(false);

    private async void DiagnoseUpdate(object? sender, RoutedEventArgs e) => await CheckAsync(false, true);

    private async Task CheckAsync(bool background, bool diagnose = false)
    {
        if (CheckingUpdate || _installing || _lifetime.IsCancellationRequested) return;
        CheckingUpdate = true;
        _timer.Stop();
        if (!background) UpdateStatus = diagnose ? "正在逐个验证更新源…" : "正在检查签名版本清单…";
        try
        {
            var result = await DesktopUpdate.ProbeAsync(_cache, UpdateSource.Id, _options.Proxy, diagnose, _lifetime.Token);
            NetworkDetail = result.Release != null || diagnose ? result.Detail : "";
            _cache = diagnose ? _cache with { ApiReset = result.Cache.ApiReset } : result.Cache;
            try { _cache.Save(CachePath); }
            catch (Exception e) when (e is IOException or UnauthorizedAccessException)
            { NetworkDetail += " · 缓存写入失败"; }
            if (diagnose) { UpdateStatus = "更新源诊断完成"; return; }
            var release = result.Release;
            if (release == null)
            {
                UpdateStatus = "检查更新失败 · " + result.Detail +
                    (Packaged && Interval.Id != "0" ? $" · {_cache.Retry.LocalDateTime:HH:mm} 后自动重试" : "");
                return;
            }
            LastCheck = $"上次检查 {DateTime.Now:MM-dd HH:mm} · {_cache.LastSource}";
            if (release.Version <= DesktopUpdate.CurrentVersion)
            {
                _availableUpdate = _ready = null;
                if (!background || !UpdateStatus.StartsWith("更新至") && !UpdateStatus.StartsWith("更新失败"))
                    UpdateStatus = $"已是最新版本（{release.Tag}）。";
            }
            else
            {
                if (_availableUpdate != release) _ready = null;
                _availableUpdate = release;
                UpdateStatus = Ready ? $"{release.Tag} 已就绪" : $"发现 {release.Tag} · {release.Description}";
                if (!Ready && Packaged && AutoDownload) await TransferAsync(release);
            }
        }
        catch (Exception ex) when (!_lifetime.IsCancellationRequested)
        { _cache = _cache.Failed(DateTimeOffset.UtcNow); UpdateStatus = $"检查更新失败 · {ex.Message}"; }
        catch (Exception) when (_lifetime.IsCancellationRequested) { }
        finally { CheckingUpdate = false; RefreshUpdateUi(); Schedule(); }
    }

    private async void DownloadUpdate(object? sender, RoutedEventArgs e)
    {
        if (CheckingUpdate || !CanDownload || _availableUpdate == null) return;
        CheckingUpdate = true;
        _timer.Stop();
        try { await TransferAsync(_availableUpdate); }
        finally { CheckingUpdate = false; RefreshUpdateUi(); Schedule(); }
    }

    private async Task TransferAsync(DesktopRelease release)
    {
        using var transfer = CancellationTokenSource.CreateLinkedTokenSource(_lifetime.Token);
        _transfer = transfer;
        Percent = 0;
        RefreshUpdateUi();
        UpdateStatus = $"正在下载 {release.Tag} · {release.Description}";
        try
        {
            var progress = new Progress<int>(n => Percent = n);
            IProgress<string> fallback = new Progress<string>(message => UpdateStatus = message);
            var package = await Task.Run(() => DesktopUpdate.PrepareAsync(release, progress, transfer.Token,
                () => fallback.Report($"增量包不可用，正在下载完整包 {release.Size / 1048576.0:F1} MB"), _options.Proxy));
            transfer.Token.ThrowIfCancellationRequested();
            _ready = package;
            UpdateStatus = $"{release.Tag} {(package.Hash != release.Hash ? "增量包" : "完整包")}已校验，可安装。请先保存当前阵容和设置。";
        }
        catch (OperationCanceledException)
        { UpdateStatus = transfer.IsCancellationRequested ? "下载已取消" : "下载超时，请重试"; }
        catch (Exception error) { UpdateStatus = $"下载失败 · {error.Message}"; }
        finally { _transfer = null; RefreshUpdateUi(); }
    }

    private void CancelDownload(object? sender, RoutedEventArgs e) => _transfer?.Cancel();

    private bool LaunchInstaller(bool restart)
    {
        if (_installing || _ready == null) return false;
        try
        {
            DesktopInstaller.Start(_ready, restart);
            _installing = true;
            return true;
        }
        catch (Exception e) { UpdateStatus = $"启动安装失败 · {e.Message}"; return false; }
    }

    private void InstallUpdate(object? sender, RoutedEventArgs e)
    {
        if (TopLevel.GetTopLevel(this) is Window window && LaunchInstaller(true)) window.Close();
    }
}
