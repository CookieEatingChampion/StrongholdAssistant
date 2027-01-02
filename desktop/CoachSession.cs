using System.Text.Json;

namespace StrongholdAssistant.Desktop;

internal sealed class CoachSession
{
    internal sealed record Frozen(CurrentRoster Start, string Map, SceneView.LivePlan Plan, string Source)
    {
        internal bool Valid(CurrentRoster live,string map) =>
            Map==map && Compatible(Start,live);

        internal static bool Compatible(CurrentRoster Start,CurrentRoster live) =>
            Start.Session==live.Session && Start.Round==live.Round &&
            Start.Shop?.SameStock(live.Shop)==true && (Start.LoosePositions??[]).SequenceEqual(live.LoosePositions??[]) &&
            (Start.EquipmentIds??[]).SequenceEqual(live.EquipmentIds??[]) &&
            (Start.Loose??[]).SequenceEqual(live.Loose??[]) && Start.UpgradedCoins==live.UpgradedCoins &&
            Start.Units.Length==live.Units.Length && Start.Units.All(u=>Find(live,u) is {} p && SameCopy(p,u));

        internal static CurrentPiece? Find(CurrentRoster live,CurrentPiece u) =>
            u.Instance!=0 ? live.Units.FirstOrDefault(v=>v.Instance==u.Instance) :
            live.Units.Where(v=>SameCopy(v,u)).ToArray() is [var only] ? only : null;

        private static bool SameCopy(CurrentPiece p,CurrentPiece u) =>
            p.Name==u.Name && p.Elite==u.Elite && p.GearMask==u.GearMask && p.GearIds.SequenceEqual(u.GearIds) && p.Equipment.SequenceEqual(u.Equipment);

        private static string? Difference(CurrentRoster live,CurrentPiece goal)
        {
            var p=Find(live,goal);
            string who=$"{goal.Name}#{goal.Instance}";
            if (p==null || !SameCopy(p,goal)) return who+" 核对精锐与装备";
            if (goal.Row<0) return p.Row<0 ? null : who+" 下场";
            if ((goal.Row,goal.Col,goal.Direction)==(p.Row,p.Col,p.Direction)) return null;
            string arrow=goal.Direction switch {"up"=>"↑","right"=>"→","down"=>"↓","left"=>"←",_=>"?"};
            return $"{who} → {goal.Row+1}行{goal.Col+1}列 {arrow}";
        }

        internal (int Step,string Missing) Compare(CurrentRoster live)
        {
            var frames=Plan.Frames!;
            var final=frames.LastOrDefault()??Start.Units;
            var missing=string.Join("、",final.Select(u=>Difference(live,u)).OfType<string>());
            if (missing.Length==0 && live.Units.Length==final.Length) return (frames.Length,"");
            for(int i=frames.Length-2;i>=0;i--)
                if(frames[i].All(u=>Difference(live,u)==null)) return (i+1,missing);
            return (Start.Units.All(u=>Difference(live,u)==null)?0:-1,missing);
        }
    }

    internal sealed record Pending(CurrentRoster Before,AdviceCard Card,string Source,long Issued)
    {
        internal bool Done(CurrentRoster live)
        {
            if (Before.Shop is not {} old || live.Shop is not {} shop || live.Session!=Before.Session ||
                live.Round!=Before.Round || live.Time<Before.Time) return false;
            var rewards=old.Rewards is {Length:>0};
            var offers=rewards?old.Rewards!:old.Offers;
            var unit=Before.Units.ElementAtOrDefault(Card.UnitIndex??-1);
            var now=unit==null?null:Frozen.Find(live,unit);
            bool paid=shop.Gold==old.Gold-Card.Cost;
            switch(Card.Kind)
            {
                case "level": return shop.Level==old.Level+1 && paid;
                case "freeze": return old.Offers.Length>0 && old.Offers.Any(o=>!o.Locked) &&
                    old.Offers.All(o=>shop.Offers.Contains(o with {Locked=true}));
                case "refresh": return shop.Level==old.Level && paid && shop.Offers.Length>0 &&
                    shop.Offers.All(o=>o.Name!="待确认") && !old.Offers.SequenceEqual(shop.Offers) &&
                    (Card.Cost>0 || shop.FreeRefreshes<old.FreeRefreshes);
                case "sell": return unit is {Instance:>0} && now==null && shop.Gold>old.Gold;
                case "field": return unit is {Row:<0} && now is {Row:>=0} &&
                    (Card.Row==null || (now.Row,now.Col)==(Card.Row,Card.Col));
                case "bench": return unit is {Row:>=0} && now is {Row:<0};
                case "equip":
                    var gear=Before.LoosePositions?.FirstOrDefault(g=>g.Col==Card.GearSlot);
                    return gear!=null && now!=null && now.Equipment.Count(n=>n==gear.Name)>unit!.Equipment.Count(n=>n==gear.Name)
                        && (gear.Instance==0 || now.GearIds.Contains(gear.Instance)) && live.LoosePositions!=null && !live.LoosePositions.Any(g=>gear.Instance!=0?g.Instance==gear.Instance:g==gear);
                case "buy": case "offer":
                    var pick=offers.ElementAtOrDefault(Card.Index??-1);
                    if(pick==null || !paid) return false;
                    if(rewards)
                    {
                        if(shop.Rewards is {Length:>0}) return false;
                    }
                    else
                    {
                        // Equal-priced operator copies are interchangeable, even if slots shift.
                        bool Equivalent(ShopOffer o) => o.Name==pick.Name && o.Item==pick.Item &&
                            o.Price==pick.Price && (!pick.Item || o.Slot==pick.Slot);
                        if(old.Offers.Count(Equivalent)-shop.Offers.Count(Equivalent)!=1) return false;
                    }
                    if(pick.Item) return (live.LoosePositions??[]).Any(g=>g.Name==pick.Name &&
                        !(Before.LoosePositions??[]).Contains(g)) ||
                        (live.Loose??[]).Count(n=>n==pick.Name)>(Before.Loose??[]).Count(n=>n==pick.Name);
                    return live.Units.Any(u=>u.Name==pick.Name && u.Instance!=0 &&
                        !Before.Units.Any(v=>v.Instance==u.Instance && v.Elite==u.Elite));
                default: return false;
            }
        }
    }

    internal static bool AddedEnemy(CurrentRoster before, CurrentRoster live,string key,int count) =>
        live.Session==before.Session && live.Round==before.Round && live.Time>before.Time && count>0 &&
        (live.Wave??[]).Where(e=>e.Id==key).Sum(e=>e.Count)-
        (before.Wave??[]).Where(e=>e.Id==key).Sum(e=>e.Count)==count;

    internal bool Reuse(CurrentRoster live,string map,Action<Frozen,CurrentRoster> show)
    {
        if(Board==null || !Board.Valid(live,map)) return false;
        show(Board,live);
        return true;
    }

    internal Frozen? Board;
    internal Pending? Order;
    private CurrentRoster? candidate;
    private long since;
    internal bool Stable(CurrentRoster live,long tick)
    {
        if(candidate!=null && candidate.Session==live.Session && live.Time<candidate.Time) return false;
        if(candidate==null || !candidate.SameAdvice(live))
        {
            candidate=live;
            since=tick;
            return false;
        }
        candidate=live;
        return tick-since>=120;
    }

    private string? file;
    private long? session;
    private int round, calls, missed, fallback, repeated, rejected;
    private long inferenceMs, receiptMs;
    private bool finished;
    private readonly List<string> issues=[];
    private readonly SortedSet<int> repeatedRounds=[],ruleRounds=[];
    private string? finalResult, models;
    internal void Record(CurrentRoster live,string action,string source,string status,long wait=0)
    {
        if(session!=live.Session)
        {
            session=live.Session;
            models=GameBridge.MatchLabel;
            file=Path.Combine(GameBridge.ConfigDirectory,"coach",DateTime.Now.ToString("yyyyMMdd-HHmmss-fff")+".jsonl");
            round=missed=fallback=repeated=rejected=0;
            inferenceMs=receiptMs=0;
            finished=false;
            finalResult=null;
            issues.Clear();
            repeatedRounds.Clear();
            ruleRounds.Clear();
        }
        if(round!=live.Round) { round=live.Round; calls=0; }
        if(status=="拒绝") rejected++;
        if(status=="耗时") inferenceMs+=wait;
        if(status is "已确认" or "未确认" or "不符" or "超时") receiptMs+=wait;
        if(status=="求解" && ++calls>1) { repeated++; repeatedRounds.Add(round); }
        if(status is "未确认" or "不符" or "超时")
        {
            missed++;
            issues.Add($"第{round}回合 {action} {status}");
        }
        bool local=source.Contains("本地规则") || source.Contains("站位回退");
        if(local && status is "待确认" or "方案") { fallback++; ruleRounds.Add(round); }
        try
        {
            if(file==null) return;
            Directory.CreateDirectory(Path.GetDirectoryName(file)!);
            File.AppendAllText(file!, JsonSerializer.Serialize(new {round,action,source,models,status,waitMs=wait,local,solves=calls,
                recomputes=Math.Max(0,calls-1)})+Environment.NewLine);
        }
        catch(Exception e) when(e is IOException or UnauthorizedAccessException) { file=null; }
    }
    internal string Finish(CurrentRoster live,string result)
    {
        if(!finished || result!="结算 · 胜负待标注")
        {
            Record(live,"本局","实况",result);
            finished=true;
            finalResult=result;
        }
        return $"本局复盘 · {finalResult} · 未确认或不符 {missed} 次 · 额外求解 {repeated} 次 · 回退 {fallback} 次 · 拒绝 {rejected} 次 · 推理 {inferenceMs} ms · 回执 {receiptMs} ms\n{models}"+
            (issues.Count>0?"\n"+string.Join(" · ",issues.TakeLast(3)):"")+
            (repeatedRounds.Count>0?"\n重复求解回合 "+string.Join("、",repeatedRounds):"")+
            (ruleRounds.Count>0?"\n规则回合 "+string.Join("、",ruleRounds):"")+
            (file==null?" · 日志写入失败":"");
    }
}
