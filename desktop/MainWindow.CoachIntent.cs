using Avalonia.Controls;
using Avalonia.Interactivity;

namespace StrongholdAssistant.Desktop;

internal sealed class CoachIntent
{
    internal readonly Dictionary<uint,int> Rules=[];
    internal readonly HashSet<uint> RoundKeep=[];
    internal readonly HashSet<string> Skip=[];
    private CurrentRoster? before;
    internal bool FreezeHandled;
    internal void Observe(CurrentRoster live)
    {
        if(before?.Session!=live.Session) Rules.Clear();
        if(before?.Session!=live.Session || before.Round!=live.Round)
        {
            RoundKeep.Clear();
            FreezeHandled=false;
        }
        if(before?.SameAdvice(live)!=true) Skip.Clear();
        if(before!=null && before.Shop?.SameStock(live.Shop)!=true) FreezeHandled=false;
        before=live;
    }
    internal uint[] Keep => Rules.Where(x=>x.Value<=1).Select(x=>x.Key).Union(RoundKeep).ToArray();
    internal object Payload(int mode)=>new {
        mode,keep=Keep,protect=Keep.Union(Rules.Where(x=>x.Value is 2 or 3).Select(x=>x.Key)).ToArray(),
        prefer=Rules.Where(x=>x.Value is 0 or 2).Select(x=>x.Key).ToArray(),
        skip=Skip.ToArray(),freeze=FreezeHandled
    };
}

public sealed partial class MainWindow
{
    private readonly CoachIntent intent=new();
    private CoachSession.Pending? freezeOrder;
    private sealed record UnitChoice(uint Id,string Title)
    {
        public override string ToString()=>Title;
    }
    private void SyncIntent(CurrentRoster live)
    {
        intent.Observe(live);
        if(tracked?.SameAdvice(live)==true && IntentUnit.ItemCount>0) return;
        var id=(IntentUnit.SelectedItem as UnitChoice)?.Id;
        var choices=live.Units.Where(u=>u.Instance!=0).Select(u=>new UnitChoice(u.Instance,
            $"{u.Name} #{u.Instance} · "+(u.Row<0?$"备战{u.Col+1}":$"{u.Row+1}行{u.Col+1}列"))).ToArray();
        IntentUnit.ItemsSource=choices;
        IntentUnit.SelectedItem=choices.FirstOrDefault(x=>x.Id==id)??choices.FirstOrDefault();
        UpdateIntentHint(live);
    }
    private void UpdateIntentHint(CurrentRoster live)
    {
        string[] labels=["叠层核心","锁定上场","优先培养","禁止出售"];
        IntentHint.Text=string.Join(" · ",live.Units.Where(u=>intent.Rules.ContainsKey(u.Instance)||intent.RoundKeep.Contains(u.Instance))
            .Select(u=>$"{u.Name}#{u.Instance} "+(intent.RoundKeep.Contains(u.Instance)?"本回合保留":labels[intent.Rules[u.Instance]])));
    }
    private void SelectPiece(CurrentPiece[] units,int row,int col)
    {
        var unit=units.FirstOrDefault(u=>u.Row==row && u.Col==col);
        IntentUnit.SelectedItem=IntentUnit.Items.OfType<UnitChoice>().FirstOrDefault(x=>x.Id==unit?.Instance);
        if(IntentUnit.SelectedItem!=null) IntentType.IsDropDownOpen=true;
    }

    private void SetIntent(object? sender,RoutedEventArgs args)
    {
        if(IntentUnit.SelectedItem is not UnitChoice choice || tracked==null || !tracked.Units.Any(u=>u.Instance==choice.Id)) return;
        intent.RoundKeep.Remove(choice.Id);
        if(IntentType.SelectedIndex is >=0 and <=3) intent.Rules[choice.Id]=IntentType.SelectedIndex;
        else intent.Rules.Remove(choice.Id);
        UpdateIntentHint(tracked);
        RetryCoach(sender,args);
    }

    private void RejectOrder(object? sender,RoutedEventArgs args)
    {
        if(tracking.Order is not {} order || tracked==null || !order.Before.SameAdvice(tracked)) return;
        if(sender!=SkipCoach)
        {
            if(order.Card.UnitIndex is not int index || tracked.Units.ElementAtOrDefault(index) is not {Instance:>0} u)
            { IntentHint.Text="请从干员列表选择需要保留的副本"; return; }
            if(sender==KeepRound) intent.RoundKeep.Add(u.Instance);
            else if(!intent.Rules.TryGetValue(u.Instance,out var rule)||rule!=0) intent.Rules[u.Instance]=1;
        }
        intent.Skip.Add(order.Card.Action);
        ClearOrder("拒绝");
        UpdateIntentHint(tracked);
        ResetCoach();
        PollCoach();
    }

    private void FinishFreeze(string state)
    {
        if(freezeOrder is {} order)
        {
            tracking.Record(order.Before,"锁定商店",order.Source,state,Environment.TickCount64-order.Issued);
            CoachReview.Text="锁定商店 · "+state;
            var shop=ScenePage.Monitor.Snapshot().Roster?.Shop;
            AppendLog("教练",$"锁店{state} · 锁定标记 {shop?.Offers.Count(o=>o.Locked)}/{shop?.Offers.Length} · 等待 {Environment.TickCount64-order.Issued} ms");
        }
        freezeOrder=null;
        FreezePanel.IsVisible=false;
    }
    private void ConfirmFreeze(object? sender,RoutedEventArgs args)=>FinishFreeze("手动确认");
    private void SkipFreeze(object? sender,RoutedEventArgs args)=>FinishFreeze("拒绝");
}
