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

    internal SessionAction Observe(MatchPhase? phase, int round)
    {
        // A quiet connection or a transitional frame does not end the match.
        if (round > 0) seenPhase = true;
        if (phase == null)
            return seenPhase ? SessionAction.Hold : SessionAction.Follow;
        seenPhase = true;
        if (phase == MatchPhase.Prep && round == 1 && lastRound > 1)
        {
            lastRound = 1;
            return SessionAction.NewMatch;
        }
        lastRound = Math.Max(lastRound, round);
        return SessionAction.Follow;
    }
}

public sealed partial class MainWindow
{
    private static readonly string[] PhaseNames = ["等待开局", "禁用分析", "休整期", "战斗中", "结算"];
    private readonly DispatcherTimer companionTimer = new() { Interval = TimeSpan.FromMilliseconds(500) };
    private MatchPhase phase;
    private bool testingPhase, startedMonitor, probing;
    private long nextProbe;
    private int generation, lastTurn;
    private string? syncedMap;
    private SessionTracker session = new();
    private bool openingDone, holding;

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
        WorkspaceTabs.SelectedIndex = 0;
        MatchTabs.SelectedIndex = 2;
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
        RecommendationPage.LibraryTemplates.Click += ManageTemplate;
        OpeningPage.BrowseRequested += () =>
        {
            RecommendationPage.SetSessionCards(OpeningPage.Recommendations, true);
            WorkspaceTabs.SelectedIndex = 1;
        };
        OpeningPage.PropertyChanged += (_, e) =>
        {
            if (e.PropertyName == nameof(OpeningPage.Recommendations))
                RecommendationPage.SetSessionCards(OpeningPage.Recommendations);
        };
        ScenePage.DraftImported += () => MatchTabs.SelectedIndex = 0;
        OpeningPage.OpeningApplied += async () =>
        {
            ScenePage.MapChanged();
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
        CancelProbe();
        openingDone = false;
        testingPhase = false;
        if (companionTimer.IsEnabled)
        {
            companionTimer.Stop();
            session = new();
            holding = false;
            lastTurn = 0;
            syncedMap = null;
            if (startedMonitor) ScenePage.Listening = false;
            CompanionButton.Content = "启动进程";
            SessionHint.Text = "进程已停止";
            phase = MatchPhase.Waiting;
            ScenePage.SetPlanningPaused(false);
            ShowPhase();
            return;
        }
        OpeningPage.ResetProbe();
        startedMonitor = !ScenePage.Listening;
        ScenePage.Listening = true;
        CompanionButton.Content = "停止进程";
        nextProbe = 0;
        companionTimer.Start();
        SetPhase(MatchPhase.Waiting);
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
            MatchPhase.Waiting => "等待准备阶段 · 确认后自动截取盟约面板",
            MatchPhase.Opening => "核对地图和禁用后，可在阵容库选择目标",
            MatchPhase.Prep => "实况自动更新 · 可查看叠层建议或导入草稿",
            MatchPhase.Battle => "战斗中暂停站位计算",
            _ => "本局结束，等待下一局"
        };
        if (!keepTab) MatchTabs.SelectedIndex = next is MatchPhase.Waiting or MatchPhase.Opening ? 1 : 2;
    }

    private async void PollSession()
    {
        if (_closed || testingPhase || !companionTimer.IsEnabled) return;
        var progress = ScenePage.Monitor.Progress;
        var action = session.Observe(progress.Phase, progress.Round);
        if (action == SessionAction.Hold)
        {
            if (!holding)
            {
                holding = true;
                if (probing) CancelProbe();
                ScenePage.SetPlanningPaused(true);
                SessionHint.Text = "等待对局同步 · 保留当前界面";
                AppendLog("本局", "阶段暂不可用，保留本局数据，暂停开局截图");
            }
            return;
        }
        if (action == SessionAction.NewMatch)
        {
            CancelProbe();
            syncedMap = null;
            openingDone = false;
            OpeningPage.ResetProbe();
            ScenePage.ClearLiveView();
            OpeningPage.ResetSession();
            RemoveTarget(null, new RoutedEventArgs());
            lastTurn = 0;
            SetPhase(MatchPhase.Waiting);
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
        if (openingDone)
        {
            if (progress.Phase is { } detected && detected != phase) SetPhase(detected);
            return;
        }
        if (progress.Phase is MatchPhase.Battle or MatchPhase.Result)
        {
            if (probing) CancelProbe();
            SessionHint.Text = "等待下一次准备阶段 · 暂不操作游戏";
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
