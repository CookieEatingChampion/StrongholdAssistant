using Avalonia.Controls;
using Avalonia.Interactivity;
using Avalonia.Threading;

namespace StrongholdAssistant.Desktop;

public sealed partial class MainWindow
{
    private readonly DispatcherTimer coachTimer = new() { Interval = TimeSpan.FromMilliseconds(100) };
    private CancellationTokenSource? coachRequest;
    private CurrentRoster? coachLive, solving;
    private readonly CoachHistory coachHistory = new();
    private string? coachContext;
    private string economyState="待推理", formationState="待调阵";
    private LiveBans[]? coachOpening;

    private void BindCoach()
    {
        BindBounties();
        CoachMode.SelectionChanged+=(_,e)=>{ if(tracked!=null) RetryCoach(null,e); };
        ScenePage.Monitor.ShopChanged+=OnCoachShop;
        ScenePage.CoachOwnsBoard=live=>WorkspaceTabs.SelectedItem==CoachTab ||
            tracking.Board?.Valid(live,_simulator.SessionMap?.Id??"")==true;
        coachTimer.Tick += (_,_) => PollCoach();
        WorkspaceTabs.SelectionChanged += (_,e) =>
        {
            if (e.Source != WorkspaceTabs) return;
            coachTimer.Stop();
            DismissBounty();
            if(solving==null) ResetCoach();
            if (WorkspaceTabs.SelectedItem == CoachTab)
            {
                coachTimer.Start();
                PollCoach();
            }
        };
        CoachAuto.IsCheckedChanged += (_,_) => { DismissBounty(); ResetCoach(); };
        CoachCloud.IsCheckedChanged += (_,_) => { DismissBounty(); ResetCoach(); };
        Closed += (_,_) => { ScenePage.Monitor.ShopChanged-=OnCoachShop; GameBridge.StopCoach(); coachTimer.Stop(); DismissBounty(); ResetCoach(); };
    }

    private void OnCoachShop()=>Dispatcher.UIThread.Post(()=>
    {
        if(coachTimer.IsEnabled) PollCoach();
    });

    private void OpenCoachSettings(object? sender, RoutedEventArgs e)
    {
        SettingsPage.CoachSettings.IsExpanded = true;
        WorkspaceTabs.SelectedItem = SettingsTab;
        Dispatcher.UIThread.Post(() => SettingsPage.CoachSettings.BringIntoView(),DispatcherPriority.Loaded);
    }

    private void RetryCoach(object? sender, RoutedEventArgs e)
    {
        ClearOrder("未确认");
        ReleaseBoard();
        expired=null;
        ResetCoach();
        DismissBounty();
        coachHistory.InFormation = false;
        PollCoach(true);
    }

    private void ResetCoach()
    {
        coachRequest?.Cancel();
        coachRequest = null;
        coachLive = solving = null;
        coachOpening = null;
        CoachStep.Text = "下一步";
        coachContext = null;
        CoachBoard.Content = null;
        CoachBoardTitle.Text = "站位图";
        CoachBoardHint.Text = "等待同步地图和干员";
        CoachBalance.Text = CoachReason.Text = CoachStatus.Text = "";
        CoachAction.Text = "等待同步";
    }

    private bool IsCurrent(CurrentRoster live) =>
        ReferenceEquals(coachLive,live) && !ScenePage.CoachPaused &&
        ScenePage.Monitor.PreparationSnapshot() is { } data &&
        (ReferenceEquals(solving,live) ? CoachSession.Frozen.Compatible(live,data.Roster) :
            live.SameAdvice(data.Roster) && coachContext == ScenePage.AdviceContext());

    private void PollCoach(bool manual = false)
    {
        CoachModels.Text = GameBridge.MatchLabel+$"\n经济 {economyState} · {formationState}";
        CoachProvider.Text = CoachCloud.IsChecked == true
            ? SettingsPage.SavedCoachModel ?? "请在模型设置中保存密钥 · 当前使用本地"
            : "本地推演";
        var progress = ScenePage.Monitor.Progress;
        SkipCoach.IsEnabled=tracking.Order!=null;
        KeepRound.IsEnabled=KeepGame.IsEnabled=tracking.Order?.Card.UnitIndex!=null;
        if(progress.Phase==MatchPhase.Result && tracked!=null && !ended)
        {
            ended=true;
            ReleaseBoard();
            ClearOrder("未确认");
            CoachReview.Text=tracking.Finish(tracked,"结算 · 胜负待标注");
        }
        if(progress.Phase is MatchPhase.Battle or MatchPhase.Result)
        {
            if(bountyContext!=null) DismissBounty();
            if(freezeOrder!=null) FinishFreeze("未确认");
            if(tracking.Order!=null) ClearOrder("未确认");
            if(coachLive!=null || coachRequest!=null || tracking.Board!=null)
            {
                ResetCoach();
                ReleaseBoard();
            }
            CoachStep.Text=progress.Phase==MatchPhase.Battle?"战斗中":"结算";
            CoachAction.Text=progress.Phase==MatchPhase.Battle?"等待下一回合":"本局结束";
            return;
        }
        if (PollBounty(progress)) return;
        if (!manual && companionTimer.IsEnabled && !ScenePage.CoachPaused &&
            ScenePage.Monitor.PreparationSnapshot() is {} sync && sync.Roster.Shop!=null &&
            sync.Roster.Units.All(u=>u.Elite!=null) && Follow(sync.Roster)) return;
        var opening = progress.Key == null && progress.Round == 0 && progress.Candidates.Length > 0
            ? progress.Candidates : null;
        if (coachOpening != null && (coachOpening != opening || !companionTimer.IsEnabled)) ResetCoach();
        if (coachLive != null && (!companionTimer.IsEnabled || !IsCurrent(coachLive))) ResetCoach();
        if (coachLive != null) return;
        if (!companionTimer.IsEnabled) { CoachAction.Text = "启动进程"; return; }
        if (coachOpening != null) return;
        if (opening != null && _simulator.Catalog != null && (manual || CoachAuto.IsChecked == true))
        {
            coachOpening = opening;
            _ = GuideOpeningAsync(opening,coachRequest = new CancellationTokenSource());
            return;
        }
        if (ScenePage.CoachPaused || ScenePage.Monitor.PreparationSnapshot() is not { } data)
        {
            CoachAction.Text = progress.Phase switch {
                MatchPhase.Battle => "战斗中，等待下一回合",
                MatchPhase.Result => "本局结束",
                _ when progress.Round == 0 && progress.Key == null => "开局后选择禁用组",
                _ => "等待休整期和商店同步"
            };
            return;
        }
        var live = data.Roster;
        if (live.Units.Any(u => u.Elite == null) || _simulator.Catalog == null || live.Round < 1)
        {
            CoachAction.Text = "等待回合和干员同步";
            return;
        }
        if (!manual && CoachAuto.IsChecked != true) { CoachAction.Text = "点击重新分析"; return; }
        SyncIntent(live);
        tracked=live;
        coachLive = live;
        coachContext = ScenePage.AdviceContext();
        CoachAction.Text = "正在分析…";
        _ = RunCoachAsync(live, coachRequest = new CancellationTokenSource());
    }

    private async Task<(int Index,string Source)> ChooseCoachAsync(string source,
        Func<string,string,CancellationToken,Task<int>> select, CancellationToken token)
    {
        if (CoachCloud.IsChecked != true || SettingsPage.SavedCoachModel == null) return (0,source);
        CoachStatus.Text = "DeepSeek 正在分析…";
        try
        {
            var (model,key) = CoachVault.Read();
            if (model == null || key == null) throw new InvalidOperationException();
            return (await select(model,key,token),source+" · DeepSeek");
        }
        catch (Exception) when (!token.IsCancellationRequested)
        {
            return (0,source+" · DeepSeek 请求失败，已采用本地首选");
        }
    }

    private async Task GuideOpeningAsync(LiveBans[] opening,CancellationTokenSource request)
    {
        try
        {
            var preferred = _simulator.HighlightTargets("preferred").ToHashSet();
            var choices = CoachDecision.RankOpening(opening,_simulator.Catalog!.Operators
                .Where(o => preferred.Contains(o.Id)).Select(o => o.Name).ToHashSet());
            CoachStep.Text = "开局 · 禁用选择";
            CoachAction.Text = "正在比较禁用组…";
            CoachBoardHint.Text = "完成消费后生成站位图";
            var (index,source) = await ChooseCoachAsync("禁用分析",
                (model,key,token) => CoachDecision.SelectOpeningAsync(choices,model,key,token),request.Token);
            var progress = ScenePage.Monitor.Progress;
            if (request.IsCancellationRequested || progress.Key != null || progress.Round != 0 ||
                progress.Candidates != opening) return;
            var pick = choices[index];
            CoachAction.Text = $"选择第 {pick.Number} 组";
            CoachBalance.Text = string.Join("、",pick.Bans);
            CoachStatus.Text = source;
            CoachReason.Text = $"禁用 {pick.Excluded} 人 · 涉及偏好 {pick.PreferredLost.Length} 人";
        }
        catch (OperationCanceledException) when (request.IsCancellationRequested) { }
        finally
        {
            if (coachRequest == request) coachRequest = null;
            request.Dispose();
        }
    }

    private async Task RunCoachAsync(CurrentRoster live, CancellationTokenSource request)
    {
        var token = request.Token;
        bool Current() => !token.IsCancellationRequested && IsCurrent(live);
        try
        {
            var started=Environment.TickCount64;
            await Task.Yield();
            if (!Current()) return;
            var history = coachHistory.Observe(live,intent.Payload(CoachMode.SelectedIndex));
            var report = coachHistory.InFormation
                ? new AdviceReport("",[],null,null,"formation")
                : await ScenePage.AnalyzeAsync(live,false,token,coach:true,history:history);
            if (!Current()) return;
            tracking.Record(live,"经济分析","教练","耗时",Environment.TickCount64-started);
            ScenePage.RememberPlan(live,report.Plan);
            var cards = report.Cards;
            var native = cards.FirstOrDefault()?.Weight != null;
            if(report.Text.Length>0) economyState=native?"原生":"未采用网络";
            formationState="站位与试战待计算";
            var source = native ? "AlphaArk" : "本地规则 · "+(report.Text.Split('\n').FirstOrDefault(line=>line.Contains("本地规则"))??"当前操作未采用经济网络");
            CoachBalance.Text = $"{live.Turn}  ·  {live.Shop!.Level} 本  ·  {live.Shop.Gold} 金";
            CoachBalance.Text += "\n" + CoachDecision.UpgradeStatus(live.Shop,report);
            if(cards.FirstOrDefault()?.Kind=="freeze")
            {
                intent.FreezeHandled=true;
                freezeOrder=new(live,cards[0],source,Environment.TickCount64);
                FreezeHint.Text="锁定商店 · 等待同步";
                FreezePanel.IsVisible=true;
                tracking.Record(live,"锁定商店",source,"待确认");
                report=report with {CoachPhase="formation"};
            }
            if (report.CoachPhase == "formation")
            {
                CoachStep.Text = "调阵";
                CoachAction.Text = "正在计算站位…";
                coachHistory.InFormation |= native;
                CoachStatus.Text = coachHistory.InFormation ? "AlphaArk · 结束经济操作" : source+" · 消费完成";
                await Task.WhenAll(DrawCoachAsync(live,token),native ? ExplainCoachAsync(live,report,token) : Task.CompletedTask);
                return;
            }
            CoachBoardHint.Text = "完成消费后生成站位图";
            CoachBoard.Content=ScenePage.RosterBoard(live.Units.Select(u=>
                new ReviewedUnit(u.Row,u.Col,u.Name,u.Elite,u.Direction,u.Equipment)).ToArray(),
                select:(r,c)=>SelectPiece(live.Units,r,c));
            if (cards.Length == 0)
            {
                CoachAction.Text = "等待商店和奖励同步";
                return;
            }
            var (index,origin) = native ? (0,source) : await ChooseCoachAsync(source,
                (model,key,ct) => CoachDecision.SelectAsync(live,report,model,key,ct),token);
            if (!Current()) return;
            var choice = cards[index];
            if(expired is {} last && last.Before.SameAdvice(live) && last.Card.Action==choice.Action)
            {
                CoachAction.Text="尚未检测到操作 · 等待实况变化";
                CoachStatus.Text="上一步超时 · "+choice.Action;
                return;
            }
            expired=null;
            mismatchSince=0;
            tracking.Order=new(live,choice,origin,Environment.TickCount64);
            tracking.Record(live,CoachDecision.Instruction(choice),origin,"待确认");
            CoachStep.Text = choice.Kind switch {
                "sell" => "出售干员", "equip" => "装备分配", "field" or "bench" => "上场调整",
                "freeze" => "锁定商店", _ => report.CoachPhase == "reward" ? "奖励选择" : "消费 · 下一步"
            };
            CoachStatus.Text = origin;
            CoachAction.Text = CoachDecision.Instruction(choice);
            if (choice.Kind=="sell" && native)
                CoachBalance.Text += $"\n预计回收 {choice.Left-live.Shop.Gold} 金  ·  以实际到账为准";
            else if (choice.Cost>0)
                CoachBalance.Text += $"\n预计支出 {choice.Cost} 金  ·  至少余 {choice.Left} 金";
            if (choice.UnitIndex is int i && i>=0 && i<live.Units.Length)
            {
                var preview = live.Units.Select(u => new ReviewedUnit(u.Row,u.Col,u.Name,u.Elite,u.Direction,u.Equipment)).ToArray();
                if (choice.Kind=="field" && choice.Row is int row && choice.Col is int col)
                    preview[i] = preview[i] with { Row=row, Col=col, Direction="right" };
                CoachBoard.Content = ScenePage.RosterBoard(preview,(preview[i].Row,preview[i].Col),select:(r,c)=>SelectPiece(live.Units,r,c));
                CoachBoardTitle.Text = choice.Kind=="field" ? "临时上场位置" : "操作目标";
                CoachBoardHint.Text = "绿色边框标出本步目标";
            }
            CoachReason.Text = string.Join("  ·  ",choice.Intents);
            if(report.Preview is {Length:>0} && index==0)
                CoachReason.Text+="\n预计后续 · 按实况核对\n"+string.Join("\n",report.Preview);
            if (choice.Kind == "refresh" && live.Shop.FreeRefreshes == null)
                CoachReason.Text += " · 核对刷新费用 ≤ 1 金";
            if (native) await ExplainCoachAsync(live,report,token);
        }
        catch (OperationCanceledException) when (token.IsCancellationRequested) { }
        catch (Exception)
        {
            if (Current())
            {
                economyState="失败";
                tracking.Record(live,"经济分析","模型不可用","未确认");
                CoachAction.Text = "点击重新分析";
                CoachStatus.Text = "局面分析失败，请核对同步状态。";
            }
        }
        finally
        {
            if (coachRequest == request) coachRequest = null;
            request.Dispose();
        }
    }

    private async Task ExplainCoachAsync(CurrentRoster live,AdviceReport report,CancellationToken token)
    {
        if (CoachCloud.IsChecked!=true || SettingsPage.SavedCoachModel==null) return;
        try
        {
            var (model,key) = CoachVault.Read();
            if (model==null || key==null) return;
            var text = await CoachDecision.ExplainAsync(live,report,model,key,token);
            if (!token.IsCancellationRequested && IsCurrent(live)) CoachStatus.Text += "\nDeepSeek 解读 · "+text;
        }
        catch (Exception)
        {
            if (!token.IsCancellationRequested && IsCurrent(live)) CoachStatus.Text += " · 解读不可用";
        }
    }

    private async Task DrawCoachAsync(CurrentRoster live, CancellationToken token)
    {
        if (live.Units.Length == 0) { CoachAction.Text = "核对上场干员"; return; }
        CoachBoardTitle.Text = "当前站位";
        CoachBoard.Content = ScenePage.RosterBoard(live.Units.Select(u =>
            new ReviewedUnit(u.Row,u.Col,u.Name,u.Elite,u.Direction,u.Equipment)).ToArray());
        if (_simulator.SessionMap is not { } map || _simulator.Catalog is not { } catalog)
        {
            CoachAction.Text = "在局内辅助中确认地图";
            CoachBoardHint.Text = "同步地图后生成推荐站位";
            return;
        }
        CoachBoardHint.Text = "正在计算整队站位…";
        var investor = ScenePage.Monitor.Progress.Bonds.FirstOrDefault(b => b.Name == "投资人")?.Stacks ?? 0;
        try
        {
            var preserve = CoachMode.SelectedIndex==0 && intent.Keep.Length==0 && coachHistory.InFormation && live.Units.Any(u=>u.Row>=0);
            var lineup = preserve ? live with { Units=live.Units.Where(u=>u.Row>=0).ToArray() } : live;
            var source=CoachStatus.Text??"调阵";
            solving=live;
            tracking.Record(live,"站位",source,"求解");
            var started=Environment.TickCount64;
            var plan = await SceneView.PlanAsync(catalog,map,lineup,_simulator.Conditions with { Investor=investor },token,coachBonds:ScenePage.Monitor.Progress.Bonds,intent:intent.Payload(CoachMode.SelectedIndex));
            if (token.IsCancellationRequested || !IsCurrent(live) || map != _simulator.SessionMap) return;
            var units = preserve ? plan.Units.Concat(live.Units.Where(u=>u.Row<0).Select(u=>
                new ReviewedUnit(u.Row,u.Col,u.Name,u.Elite,u.Direction,u.Equipment))).ToArray() : plan.Units;
            var frames=plan.Frames!.Select(frame=>preserve?
                frame.Concat(live.Units.Where(u=>u.Row<0)).ToArray():frame).ToArray();
            tracking.Record(live,"站位与试战","教练","耗时",Environment.TickCount64-started);
            var final=frames.LastOrDefault()??live.Units;
            if(intent.Keep.Any(id=>live.Units.Any(u=>u.Instance==id) && !final.Any(u=>u.Instance==id && u.Row>=0)))
            {
                CoachAction.Text="锁定干员无法全部上场";
                CoachBoardHint.Text="请核对人数和部署限制，保留当前阵容。";
                return;
            }
            var engine=plan.Title=="AlphaArk 原生站位" ? plan.Title : "本地站位回退";
            formationState=engine=="本地站位回退"?"站位回退 · 未用原生试战":"原生站位 · 已试战";
            tracking.Board=new(live,map.Id,plan with {Units=units,Frames=frames},source+" · "+engine);
            tracking.Record(live,plan.Summary+" "+plan.DefenseWarning,engine,"方案");
            checkpoint=-2;
            checkpointTime=0;
            CoachBoard.Content=null;
            ShowFrozen(tracking.Board,ScenePage.Monitor.PreparationSnapshot()?.Roster??live);
        }
        catch (Exception) when (!token.IsCancellationRequested)
        {
            if (IsCurrent(live))
            {
                CoachAction.Text = "点击重新分析";
                formationState="站位与试战失败";
                tracking.Record(live,"站位失败","本地求解","未确认");
                CoachBoardHint.Text = "站位计算失败，当前显示实况。";
            }
        }
        finally { if(ReferenceEquals(solving,live)) solving=null; }
    }
}
