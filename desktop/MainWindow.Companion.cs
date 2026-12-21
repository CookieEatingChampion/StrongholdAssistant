using Avalonia.Controls;
using Avalonia.Interactivity;
using Avalonia.Threading;

namespace StrongholdAssistant.Desktop;

internal enum MatchPhase { Waiting, Opening, Prep, Battle, Result }

public sealed partial class MainWindow
{
    private static readonly string[] PhaseNames = ["等待开局", "禁用分析", "休整期", "战斗中", "结算"];
    private readonly DispatcherTimer companionTimer = new() { Interval = TimeSpan.FromMilliseconds(500) };
    private MatchPhase phase;
    private bool testingPhase, startedMonitor, probing;
    private long nextProbe;
    private int generation, lastTurn;
    private string? syncedMap;
    private bool hadSession;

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
            if (!testingPhase && companionTimer.IsEnabled && phase == MatchPhase.Waiting)
                SetPhase(MatchPhase.Opening);
            ShowPhase();
            if (ScenePage.Monitor.Progress.Round == 0 && phase is MatchPhase.Waiting or MatchPhase.Opening)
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
        generation++;
        testingPhase = false;
        if (companionTimer.IsEnabled)
        {
            companionTimer.Stop();
            hadSession = false;
            syncedMap = null;
            if (startedMonitor) ScenePage.Listening = false;
            CompanionButton.Content = "启动陪伴";
            SessionHint.Text = "陪伴已停止";
            phase = MatchPhase.Waiting;
            ScenePage.SetPlanningPaused(false);
            ShowPhase();
            return;
        }
        startedMonitor = !ScenePage.Listening;
        ScenePage.Listening = true;
        CompanionButton.Content = "停止陪伴";
        nextProbe = 0;
        companionTimer.Start();
        SetPhase(MatchPhase.Waiting);
        PollSession();
    }

    private void StepPhase(object? sender, RoutedEventArgs e)
    {
        generation++;
        testingPhase = true;
        SetPhase((MatchPhase)Math.Clamp((int)phase + (sender == PreviousPhase ? -1 : 1), 0, PhaseNames.Length - 1));
    }

    private void FollowPhase(object? sender, RoutedEventArgs e)
    {
        testingPhase = false;
        SetPhase(ScenePage.Monitor.Progress.Phase ?? MatchPhase.Waiting);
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
        phase = next;
        ScenePage.SetPlanningPaused(phase is MatchPhase.Battle or MatchPhase.Result);
        ShowPhase();
        SessionHint.Text = testingPhase ? "自动切换已暂停 · 不改变游戏进度" : next switch
        {
            MatchPhase.Waiting => "等待禁用画面或本局同步",
            MatchPhase.Opening => "核对地图和禁用后，可在阵容库选择目标",
            MatchPhase.Prep => "实况自动更新 · 可查看叠层建议或导入草稿",
            MatchPhase.Battle => "战斗中暂停站位计算",
            _ => "本局结束，等待下一局"
        };
        MatchTabs.SelectedIndex = next is MatchPhase.Waiting or MatchPhase.Opening ? 1 : 2;
    }

    private async void PollSession()
    {
        if (_closed || testingPhase || !companionTimer.IsEnabled) return;
        var progress = ScenePage.Monitor.Progress;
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
        if (progress.Phase is { } detected)
        {
            hadSession = true;
            if (detected != phase) SetPhase(detected);
            return;
        }
        if ((phase == MatchPhase.Result || hadSession) && !ScenePage.Monitor.Connected)
        {
            hadSession = false;
            syncedMap = null;
            OpeningPage.ResetSession();
            ScenePage.MapChanged();
            RemoveTarget(null, new RoutedEventArgs());
            lastTurn = 0;
            _simulator.SetRound(0);
            SetPhase(MatchPhase.Waiting);
        }
        if (phase != MatchPhase.Waiting || probing || Environment.TickCount64 < nextProbe) return;
        probing = true;
        var id = generation;
        try
        {
            await OpeningPage.ProbeAsync(() => !_closed && generation == id && companionTimer.IsEnabled &&
                !testingPhase && phase == MatchPhase.Waiting && ScenePage.Monitor.Progress.Phase == null);
        }
        finally { probing = false; nextProbe = Environment.TickCount64 + 2500; }
    }
}
