using Avalonia.Interactivity;
using Avalonia.Controls;

namespace StrongholdAssistant.Desktop;

public sealed partial class MainWindow
{
    private readonly CoachSession tracking = new();
    private CurrentRoster? tracked;
    private int checkpoint=-2;
    private long checkpointTime;
    private long mismatchSince;
    private bool ended;
    private CoachSession.Pending? expired;
    private void ReleaseBoard()
    {
        if(tracking.Board is {} b && checkpoint!=b.Plan.Steps.Length)
            tracking.Record(b.Start,checkpoint>=0?b.Plan.Steps[checkpoint]:"偏离计划",b.Source,
                "未确认",Environment.TickCount64-checkpointTime);
        tracking.Board=null;
        checkpoint=-2;
    }

    private void SetCoachResult(object? sender,RoutedEventArgs args)
    {
        if(tracked!=null && sender is Button b)
            CoachReview.Text=tracking.Finish(tracked,b.Content?.ToString()??"未知");
    }

    private void ClearOrder(string status)
    {
        if(tracking.Order is {} p)
            tracking.Record(p.Before,p.Card.Action,p.Source,status,Environment.TickCount64-p.Issued);
        tracking.Order=null;
    }

    private bool Follow(CurrentRoster live)
    {
        var tick=Environment.TickCount64;
        if(tracked!=null && (tracked.Session!=live.Session || tracked.Round!=live.Round))
        {
            if(tracked.Session==live.Session && live.Round<tracked.Round) return true;
            ClearOrder("未确认");
            ReleaseBoard();
            mismatchSince=0;
        }
        if(!tracking.Stable(live,tick))
        {
            CoachStatus.Text="等待同步";
            return true;
        }
        if(tracked!=null && tracked.Session!=live.Session) CoachReview.Text="";
        if(freezeOrder==null && ReferenceEquals(tracked,live) && tracking.Board!=null &&
            tracking.Board.Map==(_simulator.SessionMap?.Id??"") && CoachBoard.Content!=null) return true;
        SyncIntent(live);
        if(freezeOrder is {} pending)
        {
            if(pending.Done(live)) FinishFreeze("已确认");
            else if(live.Session!=pending.Before.Session || live.Round!=pending.Before.Round ||
                !pending.Before.Shop!.SameStock(live.Shop)) FinishFreeze("未确认");
            else if(tick-pending.Issued>1500) FreezeHint.Text="锁定商店 · 未收到完整标志，可手动确认";
        }
        tracked=live;
        ended=false;
        if(tracking.Board is {} board)
        {
            if(tracking.Reuse(live,_simulator.SessionMap?.Id??"",ShowFrozen)) return true;
            tracking.Record(live,"消费、装备、地图或阵容变化","调阵","失效");
            ReleaseBoard();
            coachHistory.InFormation=false;
            ResetCoach();
        }
        if(tracking.Order is not {} order) return false;
        var wait=tick-order.Issued;
        var confirmed=order.Done(live);
        if(order.Before.SameAdvice(live)) mismatchSince=0;
        else if(mismatchSince==0) mismatchSince=tick;
        if(!confirmed && wait<30000 && (mismatchSince==0 || tick-mismatchSince<2500))
        {
            CoachAction.Text=CoachDecision.Instruction(order.Card);
            CoachStatus.Text=order.Source+" · 等待同步／尚未检测到";
            return true;
        }
        var status=confirmed?"已确认":wait>=30000?"超时":"不符";
        var expected=order.Card.Kind switch {
            "level"=>"等级和扣款","buy" or "offer"=>"卡位与入手副本","refresh"=>"新商店与刷新费",
            "freeze"=>"锁定标志","sell"=>"实例移除与到账","equip"=>"装备槽与持有人",_=>"目标实例和格位"
        };
        mismatchSince=0;
        var receipt=$"{order.Card.Action} · {status}"+(confirmed?"":" · 请核对"+expected);
        CoachReview.Text=receipt;
        if(status=="超时" && order.Before.SameAdvice(live)) expired=order;
        ClearOrder(status);
        ResetCoach();
        return false;
    }

    private void ShowFrozen(CoachSession.Frozen board,CurrentRoster live)
    {
        var plan=board.Plan;
        var (step,missing)=board.Compare(live);
        if(checkpoint!=step)
        {
            tracking.Record(live,step>0?plan.Steps[step-1]:"核对站位",board.Source,
                step<0?"不符":missing==""?"完全相同":step==0?"待确认":"已确认",
                checkpointTime==0?0:Environment.TickCount64-checkpointTime);
            if(step>=0 && step<plan.Steps.Length)
                tracking.Record(live,plan.Steps[step],board.Source,"下一步");
            checkpoint=step;
            checkpointTime=Environment.TickCount64;
        }
        var warning=plan.DefenseWarning;
        CoachStatus.Text=board.Source+" · 冻结方案"+
            (string.IsNullOrEmpty(warning)?"":"\n防线风险 · "+warning);
        CoachStep.Text=step<0?"偏离计划":$"调阵 {step}/{plan.Steps.Length}";
        CoachAction.Text=missing==""?(string.IsNullOrEmpty(warning)?"已经完全相同，可以准备开战":"已按图完成，请核对防线"):
            step<0?"按目标图核对差异":plan.Steps[step];
        CoachReason.Text=string.Join("\n",plan.Steps.Select((s,i)=>$"{(i<step?"✓":"·")} {i+1}. {s}"))+
            (missing==""?"":"\n待调整 · "+missing);
        CoachBoardTitle.Text="最终站位 · "+_simulator.SessionMap?.Name;
        CoachBoardHint.Text=plan.Summary;
        CoachBoard.Content??=ScenePage.RosterBoard(plan.Units, threats:plan.Threats,
            select:(r,c)=>SelectPiece(plan.Frames!.LastOrDefault()??board.Start.Units,r,c));
    }
}
