using Avalonia.Controls;
using Avalonia.Interactivity;

namespace StrongholdAssistant.Desktop;

public sealed partial class MainWindow
{
    private sealed record Bounty(string EffectId,string Name,string Enemy,int Coin,int Rounds,string EnemyKey,int Count)
    {
        public override string ToString() => $"{Enemy} · {Coin} 金 · {Name}";
    }
    private sealed record BountyPick(int Index,string Source);
    private static readonly int[] BountyRounds = [3,9,11];
    private ComboBox[] BountyBoxes => [BountyA,BountyB,BountyC];
    private (string? Key,int Round)? lastBounty;
    private (string? Key,int Round,MatchPhase? Phase)? bountyContext;
    private CurrentRoster? bountyRoster;
    private int bountyVersion;
    private Bounty? pendingBounty;
    private long bountyIssued;

    private void FinishBounty(string state)
    {
        if (pendingBounty is {} card && bountyRoster is {} original)
        {
            tracking.Record(original,card.EffectId+" "+card.Enemy,CoachStatus.Text??"悬赏",state,
                Environment.TickCount64-bountyIssued);
            CoachReview.Text=$"悬赏 {card.Enemy} · {state}";
        }
        pendingBounty=null;
    }

    private void ConfirmBounty(object? sender,RoutedEventArgs args)
    {
        FinishBounty("手动确认");
        CloseBounties(sender,args);
    }
    private bool fillingBounties;

    private void BindBounties()
    {
        BountyTurn.SelectionChanged += async (_,_) =>
        {
            if (!fillingBounties && BountyPanel.IsVisible && BountyTurn.SelectedIndex>=0)
                await LoadBounties(BountyTurn.SelectedIndex,false,false);
        };
        foreach (var box in BountyBoxes)
            box.SelectionChanged += (_,_) =>
            {
                if (fillingBounties || !BountyPanel.IsVisible) return;
                FinishBounty("未确认");
                bountyVersion++;
                CoachAction.Text = "比较三张悬赏";
                CoachStatus.Text = CoachBalance.Text = "";
                BountyNote.Text = "按画面顺序选好三张，再点击比较。";
            };
    }

    private bool PollBounty(MatchProgress p)
    {
        if (bountyContext is {} context)
        {
            var live = ScenePage.Monitor.Snapshot().Roster;
            if (pendingBounty is {} card && bountyRoster is {} original &&
                context==(p.Key,p.Round,p.Phase) && live!=null && original.Session==live.Session)
            {
                if(!tracking.Stable(live,Environment.TickCount64)) return true;
                if(CoachSession.AddedEnemy(original,live,card.EnemyKey,card.Count))
                {
                    FinishBounty("敌情吻合");
                    DismissBounty();
                    return false;
                }
                BountyNote.Text="等待同步 · 尚未检测到悬赏敌人，可按实际选择手动确认";
                if(Environment.TickCount64-bountyIssued<30000) return true;
                FinishBounty("超时");
                DismissBounty();
                return false;
            }
            if (context == (p.Key,p.Round,p.Phase) &&
                (bountyRoster==null || live!=null && bountyRoster.SameAdvice(live))) return true;
            DismissBounty();
        }
        int index = Array.IndexOf(BountyRounds,p.Round);
        if (!companionTimer.IsEnabled || CoachAuto.IsChecked!=true || p.Phase!=MatchPhase.Prep ||
            index<0 || lastBounty==(p.Key,p.Round)) return false;
        lastBounty=(p.Key,p.Round);
        _ = LoadBounties(index,true,true);
        return true;
    }

    private void DismissBounty()
    {
        FinishBounty("未确认");
        bountyVersion++;
        bountyContext=null;
        bountyRoster=null;
        BountyPanel.IsVisible=false;
    }

    private void CloseBounties(object? sender,RoutedEventArgs args)
    {
        DismissBounty();
        ResetCoach();
        PollCoach();
    }

    private async void OpenBounties(object? sender,RoutedEventArgs args)
    {
        var p=ScenePage.Monitor.Progress;
        var index=Array.IndexOf(BountyRounds,p.Round);
        if (index>=0) lastBounty=(p.Key,p.Round);
        await LoadBounties(Math.Max(index,0),index>=0,false);
    }

    private async void ReadBounties(object? sender,RoutedEventArgs args) =>
        await LoadBounties(BountyTurn.SelectedIndex,true,false);

    private async Task LoadBounties(int index,bool scan,bool automatic)
    {
        if (index<0) return;
        FinishBounty("未确认");
        ResetCoach();
        var p=ScenePage.Monitor.Progress;
        var turn=BountyRounds[index];
        bountyContext=(p.Key,p.Round,p.Phase);
        var current=ScenePage.Monitor.Snapshot().Roster;
        bountyRoster=current?.Round==turn && p.Round==turn && p.Phase==MatchPhase.Prep ? current : null;
        var version=++bountyVersion;
        BountyPanel.IsVisible=true;
        CoachStep.Text="悬赏选择";
        CoachAction.Text=scan ? "正在识别悬赏…" : "按顺序选择三张悬赏";
        CoachBoardHint.Text="完成悬赏选择后继续常规指导";
        BountyNote.Text="同名悬赏请核对敌人名称。";
        fillingBounties=true;
        BountyTurn.SelectedIndex=index;
        foreach (var box in BountyBoxes) box.ItemsSource=null;
        fillingBounties=false;
        try
        {
            var cards=await GameBridge.RunAsync<Bounty[]>(new { action="bountyPool",turn });
            if (version!=bountyVersion) return;
            fillingBounties=true;
            foreach (var box in BountyBoxes) box.ItemsSource=cards.OrderBy(c=>c.Enemy).ToArray();
            fillingBounties=false;
            if (!scan) return;
            var ids=await _capture.CaptureBountiesAsync(SettingsPage.Selected.Id,turn);
            if (version!=bountyVersion) return;
            if (ids.Length!=3 || ids.Distinct().Count()!=3 || ids.Any(id=>!cards.Any(c=>c.EffectId==id)))
            {
                if (automatic) { CloseBounties(null,new RoutedEventArgs()); return; }
                CoachAction.Text="手动选择三张悬赏";
                BountyNote.Text="未认全三张卡，可重试识别或按画面顺序填写。";
                return;
            }
            fillingBounties=true;
            for (var i=0;i<3;i++) BountyBoxes[i].SelectedItem=cards.Single(c=>c.EffectId==ids[i]);
            fillingBounties=false;
            await RankBounties();
        }
        catch (Exception)
        {
            if (version!=bountyVersion) return;
            fillingBounties=false;
            if (automatic) { CloseBounties(null,new RoutedEventArgs()); return; }
            CoachAction.Text="核对悬赏";
            BountyNote.Text="读取失败，请检查截图设备，或手动选取候选。";
        }
    }

    private async void CompareBounties(object? sender,RoutedEventArgs args) => await RankBounties();

    private async Task RankBounties()
    {
        var chosen=BountyBoxes.Select(b=>b.SelectedItem).OfType<Bounty>().ToArray();
        if (chosen.Distinct().Count()!=3)
        {
            BountyNote.Text="请选择三张不同的悬赏。";
            return;
        }
        var version=++bountyVersion;
        CoachAction.Text="正在比较悬赏…";
        var p=ScenePage.Monitor.Progress;
        var live=bountyRoster;
        try
        {
            var result=await GameBridge.RunAsync<BountyPick>(new {
                action="bountyAdvice",turn=BountyRounds[BountyTurn.SelectedIndex],ids=chosen.Select(c=>c.EffectId),
                units=live?.Units ?? [],loose=live?.Loose,loosePositions=live?.LoosePositions,shop=live?.Shop,
                stage=_simulator.SessionMap?.Id ?? p.MapId,bans=p.Bans,bonds=p.Bonds
            });
            if (version!=bountyVersion) return;
            var pick=chosen[result.Index];
            CoachAction.Text=$"选择第 {result.Index+1} 张 · {pick.Enemy}";
            CoachBalance.Text=$"{pick.Name} · {pick.Rounds} 场 · 击倒奖励 {pick.Coin} 金";
            CoachStatus.Text=result.Source;
            if(live!=null)
            {
                pendingBounty=pick;
                bountyIssued=Environment.TickCount64;
                tracking.Record(live,pick.EffectId+" "+pick.Enemy,result.Source,"待确认");
            }
            BountyNote.Text="核对敌人名称并在游戏中选择，等待敌情同步或手动确认。";
        }
        catch (Exception)
        {
            if (version==bountyVersion) CoachAction.Text="重新比较悬赏";
        }
    }
}
