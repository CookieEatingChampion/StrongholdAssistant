using Avalonia.Controls;
using Avalonia.Interactivity;
using Avalonia.Threading;

namespace StrongholdAssistant.Desktop;

internal enum MatchPhase { Waiting, Opening, Prep, Battle, Result }

internal enum SessionAction { Follow, Hold, NewMatch }

internal sealed class SessionTracker
{
    private int lastRound;
    private bool seenPhase;

    private string? key;
    private bool ended;

    internal SessionAction Observe(MatchPhase? phase, int round, string? incoming = null)
    {
        if (incoming != null && incoming != key ||
            round == 1 && lastRound > 1 && phase is MatchPhase.Prep or MatchPhase.Battle ||
            ended && phase == MatchPhase.Prep && round <= lastRound)
        {
            key = incoming;
            lastRound = round;
            ended = phase == MatchPhase.Result;
            seenPhase = true;
            return SessionAction.NewMatch;
        }
        if (round > lastRound) ended = false;
        if (phase == MatchPhase.Result) ended = true;
        // A quiet connection or a transitional frame does not end the match.
        if (round > 0) seenPhase = true;
        if (phase == null)
            return seenPhase ? SessionAction.Hold : SessionAction.Follow;
        seenPhase = true;
        lastRound = Math.Max(lastRound, round);
        return SessionAction.Follow;
    }
}

public sealed partial class MainWindow
{
    private static readonly string[] PhaseNames = ["等待开局", "禁用分析", "休整期", "战斗中", "结算"];
    private readonly DispatcherTimer companionTimer = new() { Interval = TimeSpan.FromMilliseconds(500) };
    private MatchPhase phase;
    private bool testingPhase, probing;
    private long nextProbe;
    private int generation, lastTurn;
    private string? syncedMap;
    private SessionTracker session = new();
    private bool openingDone, holding;
    private string? appliedKey;
    private bool appliedExact;
    private string? lastBanStatus;
    private LiveBans[] candidates = [];

    private void ResetMatch()
    {
        CancelProbe();
        appliedKey = syncedMap = null;
        appliedExact = false;
        lastBanStatus = null;
        openingDone = holding = false;
        candidates = [];
        nextProbe = lastTurn = 0;
        OpeningPage.ResetProbe();
        ScenePage.ClearLiveView();
        _simulator.StopFollowing();
        OpeningPage.ResetSession();
        if (WorkspaceTabs.SelectedItem == LibraryTab)
            _ = RecommendationPage.LoadAsync(OpeningPage.RecommendationContext);
        RemoveTarget(null, new RoutedEventArgs());
        _simulator.SetRound(0);
        SetPhase(MatchPhase.Waiting);
    }

    private void ResetSession()
    {
        session = new();
        ResetMatch();
        _ = ResetCaptureRoundAsync();
    }

    private async Task ResetCaptureRoundAsync()
    {
        try { await _capture.ResetRoundAsync(); }
        catch (Exception ex) { AppendLog("回合识别", ex.Message); }
    }

    private void VisualRound(int turn)
    {
        if (!companionTimer.IsEnabled || testingPhase || ScenePage.Monitor.Connected) return;
        if (turn == 1 && lastTurn > 1)
        {
            session = new();
            ResetMatch();
        }
        lastTurn = turn;
    }

    private async void CancelProbe()
    {
        generation++;
        if (!probing) return;
        try { await _capture.CancelOpeningAsync(); }
        catch (Exception ex) { AppendLog("开局分析", ex.Message); }
    }

    internal void SetTarget(RecommendationCard card)
    {
        _simulator.Target = card;
        ClearTarget.Content = $"目标 · {card.Title} ×";
        ClearTarget.IsVisible = true;
        ToolTip.SetTip(ClearTarget, "取消本局目标 · " + card.Title);
        WorkspaceTabs.SelectedItem = SessionTab;
        MatchTabs.SelectedIndex = 1;
        if (HighlightButton.IsChecked == true) _ = UpdateHighlightAsync();
    }

    private void RemoveTarget(object? sender, RoutedEventArgs e)
    {
        _simulator.Target = null;
        ClearTarget.IsVisible = false;
        if (HighlightButton.IsChecked == true) _ = UpdateHighlightAsync();
    }

    private void BindCompanion()
    {
        ScenePage.Monitor.OpeningDiagnostic += message => Dispatcher.UIThread.Post(() =>
        {
            if (!_closed) AppendLog("开局解析", message);
        });
        ScenePage.BindRecommendations(OpeningPage);
        RecommendationPage.LibraryTemplates.Click += ManageTemplate;
        OpeningPage.PropertyChanged += (_, e) =>
        {
            if (e.PropertyName == nameof(OpeningPage.Recommendations))
                RecommendationPage.SetSessionCards(OpeningPage.Recommendations);
        };
        OpeningPage.OpeningApplied += async () =>
        {
            ScenePage.MapChanged();
            if (WorkspaceTabs.SelectedItem == LibraryTab)
                _ = RecommendationPage.LoadAsync(OpeningPage.RecommendationContext);
            if (!testingPhase && companionTimer.IsEnabled && phase == MatchPhase.Waiting && !probing)
            {
                openingDone = true;
                SetPhase(MatchPhase.Prep);
            }
            ShowPhase();
            if (!probing && ScenePage.Monitor.Progress.Round == 0 && phase is MatchPhase.Waiting or MatchPhase.Opening)
            {
                lastTurn = 0;
                _simulator.SetRound(0);
                try { await _capture.ResetRoundAsync(); }
                catch (Exception ex) { AppendLog("回合识别", ex.Message); }
            }
        };
        companionTimer.Tick += (_,_) => PollSession();
    }

    private void ToggleCompanion(object? sender, RoutedEventArgs e)
    {
        testingPhase = false;
        if (companionTimer.IsEnabled)
        {
            companionTimer.Stop();
            ScenePage.Listening = false;
            ResetSession();
            CompanionButton.Content = "启动进程";
            SessionHint.Text = "进程已停止";
            return;
        }
        ResetSession();
        ScenePage.Listening = true;
        CompanionButton.Content = "停止进程";
        companionTimer.Start();
        PollSession();
    }

    private void StepPhase(object? sender, RoutedEventArgs e)
    {
        CancelProbe();
        testingPhase = true;
        SetPhase((MatchPhase)Math.Clamp((int)phase + (sender == PreviousPhase ? -1 : 1), 0, PhaseNames.Length - 1));
    }

    private void FollowPhase(object? sender, RoutedEventArgs e)
    {
        testingPhase = false;
        SetPhase(openingDone ? ScenePage.Monitor.Progress.Phase ?? MatchPhase.Prep : MatchPhase.Waiting);
        if (companionTimer.IsEnabled) PollSession();
    }

    private void ShowPhase()
    {
        PhaseLabel.Text = (testingPhase ? "测试 · " : "") + PhaseNames[(int)phase] +
            (_simulator.SessionMap is { } m ? " · " + m.Name : "");
        PreviousPhase.IsEnabled = phase != MatchPhase.Waiting;
        NextPhase.IsEnabled = phase != MatchPhase.Result;
        AutoPhase.IsVisible = testingPhase;
    }

    private void SetPhase(MatchPhase next)
    {
        bool keepTab = !testingPhase && phase is (MatchPhase.Prep or MatchPhase.Battle or MatchPhase.Result)
            && next is (MatchPhase.Prep or MatchPhase.Battle or MatchPhase.Result);
        phase = next;
        ScenePage.SetPlanningPaused(phase is MatchPhase.Battle or MatchPhase.Result);
        ShowPhase();
        SessionHint.Text = testingPhase ? "自动切换已暂停 · 不改变游戏进度" : next switch
        {
            MatchPhase.Waiting => "等待开局禁用同步",
            MatchPhase.Opening => "核对地图和禁用后，可在阵容库选择目标",
            MatchPhase.Prep => "实况自动更新 · 可切换站位偏好",
            MatchPhase.Battle => "战斗中暂停站位计算",
            _ => "结算中 · 等待后续回合或新局"
        };
        if (!keepTab) MatchTabs.SelectedIndex = next is MatchPhase.Waiting or MatchPhase.Opening ? 0 : 1;
    }

    private void ShowBanStatus(string message)
    {
        SessionHint.Text = message;
        OpeningPage.ShowNetworkStatus(message);
        if (lastBanStatus == message) return;
        lastBanStatus = message;
        AppendLog("禁用同步", message);
    }

    private async void PollSession()
    {
        if (_closed || testingPhase || !companionTimer.IsEnabled) return;
        if (ScenePage.Monitor.TryTakeMatchEnd())
        {
            ResetSession();
            AppendLog("本局", "对局已结束 · 清除本局数据，等待下一局");
            return;
        }
        var progress = ScenePage.Monitor.Progress;
        var action = session.Observe(progress.Phase, progress.Round, progress.Key);
        if (action == SessionAction.NewMatch)
        {
            ResetMatch();
            AppendLog("本局", "新对局已确认，清除上局禁用、推荐与实况");
        }
        if (progress.Candidates.Length != 0 && progress.Key == null && progress.Round == 0)
        {
            if (progress.Candidates != candidates)
            {
                if (openingDone || holding || phase == MatchPhase.Result)
                {
                    ResetMatch();
                    session = new();
                }
                candidates = progress.Candidates;
                OpeningPage.ShowCandidates(candidates);
                SessionHint.Text = "已收到候选禁用 · 等待游戏确认";
            }
            return;
        }
        if (candidates.Length != 0)
        {
            candidates = [];
            OpeningPage.ShowCandidates(candidates);
        }
        if (phase == MatchPhase.Result && progress.Key == null && progress.Phase == null && !ScenePage.Monitor.Connected)
        {
            ResetSession();
            AppendLog("本局", "结算后对局连接已关闭，等待下一局");
            return;
        }
        bool pendingBans = progress.Bans is { } incoming && progress.Key != null &&
            (appliedKey != progress.Key || !appliedExact && incoming.Exclusions != null);
        if (action == SessionAction.Hold && !pendingBans)
        {
            if (!holding)
            {
                holding = true;
                if (probing) CancelProbe();
                ScenePage.SetPlanningPaused(true);
                SessionHint.Text = openingDone ? "等待对局同步 · 保留当前界面" :
                    "等待禁用同步 · 可在开局分析手动补录";
                AppendLog("本局", "阶段暂不可用，保留本局数据，暂停开局截图");
            }
            return;
        }
        if (holding && progress.Phase != null)
            SetPhase(openingDone ? progress.Phase.Value : MatchPhase.Waiting);
        holding = false;
        if (progress.MapId != null && syncedMap != progress.MapId &&
            OpeningPage.Maps.FirstOrDefault(m => m.Id == progress.MapId) is { } map)
        {
            syncedMap = progress.MapId;
            OpeningPage.SelectedMap = map;
            _simulator.SyncMap(map.Id);
            ScenePage.MapChanged();
            ShowPhase();
        }
        if (progress.Round > 0 && progress.Round != lastTurn)
        {
            lastTurn = progress.Round;
            _simulator.SetRound(lastTurn);
            _simulator.SetConditions(_simulator.Conditions with { Turn = lastTurn });
        }
        if (pendingBans && progress.Bans is { } bans && progress.Key is { } key)
        {
            var choices = OpeningPage.MainChoices.Concat(OpeningPage.SubChoices).Select(c => c.Name).ToHashSet();
            if (choices.Count == 0) return;
            var missing = bans.Names.Where(name => !choices.Contains(name)).ToArray();
            if (missing.Length > 0)
            {
                var message = "禁用名单无法应用 · 开局选项缺少 " + string.Join("、", missing);
                ShowBanStatus(message);
                return;
            }
            if (probing) { CancelProbe(); return; }
            if (OpeningPage.Busy || Environment.TickCount64 < nextProbe) return;
            appliedKey = key;
            appliedExact = bans.Exclusions != null;
            var epoch = generation;
            bool Current() => epoch == generation && companionTimer.IsEnabled && ScenePage.Monitor.Progress.Key == key;
            try
            {
                if (!openingDone || progress.Phase is { } detected && phase != detected)
                    SetPhase(progress.Phase ?? MatchPhase.Opening);
                openingDone = true;
                AppendLog("禁用同步", $"开始应用禁用 · {bans.Names.Length} 项盟约");
                await OpeningPage.ApplyLive(bans, Current);
                if (Current())
                {
                    AppendLog("禁用同步", OpeningPage.Status);
                    AppendLog("禁用同步", OpeningPage.RecommendationsStatus);
                    if (phase == MatchPhase.Opening) SessionHint.Text = OpeningPage.Status;
                }
                else if (epoch == generation) appliedKey = null;
            }
            catch (Exception ex)
            {
                if (epoch != generation) return;
                openingDone = false;
                appliedKey = null;
                nextProbe = Environment.TickCount64 + 5000;
                SessionHint.Text = "禁用同步失败，稍后重试";
                AppendLog("禁用同步", ex.Message);
            }
            return;
        }
        if (openingDone)
        {
            if (progress.Phase is { } detected && detected != phase) SetPhase(detected);
            return;
        }
        if (progress.Phase is MatchPhase.Battle or MatchPhase.Result)
        {
            if (phase != progress.Phase) SetPhase(progress.Phase.Value);
            if (probing) CancelProbe();
            SessionHint.Text = "等待下一次准备阶段 · 暂不操作游戏";
            return;
        }
        if (phase is MatchPhase.Battle or MatchPhase.Result) SetPhase(MatchPhase.Waiting);
        if (SettingsPage.Selected.Id == "pc")
        {
            var detail = ScenePage.Monitor.Failure;
            var hint = detail ?? (progress.Round > 0
                ? "本局禁用尚未同步 · 可在开局分析手动补录"
                : "等待开局禁用同步");
            ShowBanStatus(hint);
            return;
        }
        if (OpeningPage.OpeningBlocked)
        {
            SessionHint.Text = "自动操作已暂停 · 可导入截图或重新启动进程";
            return;
        }
        if (probing || Environment.TickCount64 < nextProbe) return;
        probing = true;
        var id = generation;
        try
        {
            bool Active() => !_closed && generation == id && companionTimer.IsEnabled && !testingPhase;
            var captured = await OpeningPage.ProbeAsync(Active);
            if (!Active()) return;
            if (captured)
            {
                openingDone = true;
                AppendLog("开局分析", OpeningPage.Status);
                SetPhase(ScenePage.Monitor.Progress.Phase ?? MatchPhase.Prep);
                if (OpeningPage.ManualClose) SessionHint.Text = "已取得截图 · 请手动关闭游戏内的盟约面板";
            }
            else SessionHint.Text = OpeningPage.Status;
        }
        finally { probing = false; nextProbe = Environment.TickCount64 + 1500; }
    }
}
