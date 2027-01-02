using Avalonia.Controls;
using Avalonia.Headless;
using Avalonia.Threading;
using StrongholdAssistant.Desktop;

internal static class CoachTests
{
    private static void CheckTracking(AdviceCard buy)
    {
        var a=new CurrentPiece(1,2,"空弦",true,"right",["盾"],10) { GearIds=[7] };
        var b=a with { Col=3,Instance=11,GearIds=[8] };
        var start=new CurrentRoster(10,5,[a,b],12,new(7,1,1,[new(2,"空弦",false,3,false)]));
        var moved=start with {Time=11,Units=[a with {Col=3},b with {Col=2}]};
        var done=moved with {Time=12,Units=[moved.Units[0] with {Direction="up"},moved.Units[1]]};
        var tracker=new CoachSession();
        int calls=0;
        (int Step,string Missing) Check(CurrentRoster r)
        {
            (int,string) result=default;
            if(!tracker.Reuse(r,"m10",(board,live)=>result=board.Compare(live)))
            {
                calls++;
                tracker.Record(r,"站位","本地规则","求解");
                tracker.Board=new(r,"m10",new([],0,"","","",["交换","转向"],[],[moved.Units,done.Units]),"本地规则");
                return tracker.Board.Compare(r);
            }
            return result;
        }
        if(Check(start).Step!=0 || Check(moved).Step!=1 || Check(moved).Step!=1 ||
            Check(moved with {Units=[moved.Units[0] with { Direction="left" },moved.Units[1]]}).Step!=-1 ||
            Check(done)!=(2,"") || calls!=1) throw new Exception("Frozen position drift");
        if(tracker.Board!.Valid(done with {Units=[done.Units[0] with {GearIds=[8]},done.Units[1]]},"m10") ||
            tracker.Board.Valid(done with {Round=6},"m10") || tracker.Board.Valid(done with {Session=19},"m10"))
            throw new Exception("Stale plan reused");
        if(Check(done with {Shop=start.Shop! with { Offers=[start.Shop.Offers[0] with {Locked=true}] }})!=(2,"") || calls!=1)
            throw new Exception("Lock triggered a new solve");
        Check(done with {Shop=start.Shop! with {Gold=1}});
        if(calls!=2 || !tracker.Finish(done,"通关").Contains("额外求解 1")) throw new Exception("Replay");
        if(tracker.Stable(start,0) || !tracker.Stable(start,800) || tracker.Stable(moved,900) ||
            tracker.Stable(start,1700) || !tracker.Stable(moved,1800)) throw new Exception("Stability");
        bool Ack(string kind, CurrentRoster live, int cost=0,CurrentRoster? before=null) =>
            new CoachSession.Pending(before??start,buy with {Kind=kind,Index=0,Cost=cost,UnitIndex=0,GearSlot=2},"",0).Done(live);
        var paid=start with {Shop=start.Shop! with {Gold=4,Offers=[]}};
        var got=paid with {Units=[a,b,a with {Instance=20,Col=4}]};
        var twins=start with {Shop=start.Shop! with {Offers=[start.Shop.Offers[0],start.Shop.Offers[0] with {Slot=3}]}};
        var otherSlot=got with {Shop=paid.Shop! with {Offers=start.Shop.Offers}};
        if(!Ack("buy",otherSlot,3,twins) || Ack("buy",otherSlot with {Units=start.Units},3,twins) ||
            Ack("buy",otherSlot with {Shop=twins.Shop! with {Gold=4}},3,twins))
            throw new Exception("Duplicate offer receipt");
        if(!CoachDecision.Instruction(buy with {Kind="refresh",Names=["泡泡","空弦"]}).Contains("找泡泡、空弦"))
            throw new Exception("Refresh target");
        var bench=start with {Units=[a with {Row=-1},b]};
        var item=start with {LoosePositions=[new(2,"刀",9)]};
        var worn=start with {LoosePositions=[],Units=[a with {Equipment=["盾","刀"],GearIds=[7,9]},b]};
        var reward=start with {Shop=start.Shop! with {Rewards=start.Shop.Offers}};
        if(Ack("buy",paid,3) || !Ack("buy",got,3) || Ack("buy",got with {Time=8},3) ||
            !Ack("offer",got with {Shop=start.Shop},0,reward) ||
            !Ack("bench",bench) || !Ack("field",start,0,bench) ||
            !Ack("equip",worn,0,item) || Ack("equip",worn with {Units=[a,b]},0,item) ||
            !Ack("sell",start with {Units=[b],Shop=start.Shop with {Gold=8}}) ||
            !Ack("level",start with {Shop=start.Shop with {Level=2,Gold=6}},1) ||
            !Ack("refresh",start with {Shop=start.Shop with {Offers=[new(1,"泡泡",false,1,false)],Gold=6}},1) ||
            !Ack("freeze",start with {Shop=start.Shop with {Offers=[start.Shop.Offers[0] with {Locked=true}]}}) ||
            !CoachSession.AddedEnemy(start,done with {Wave=[new("enemy",0,1)]},"enemy",1))
            throw new Exception("Receipt");
    }

    private sealed class Stub : HttpMessageHandler
    {
        protected override async Task<HttpResponseMessage> SendAsync(HttpRequestMessage request,CancellationToken token)
        {
            var body = await request.Content!.ReadAsStringAsync(token);
            if (request.RequestUri?.Host != "api.deepseek.com" || body.Contains("sk-test") ||
                body.Contains("Instance") || request.Headers.Authorization?.Parameter != "sk-test")
                throw new Exception("Unexpected request");
            return new(System.Net.HttpStatusCode.OK) {
                Content = new StringContent("""{"choices":[{"message":{"content":"{\"choice\":1}"}}]}""")
            };
        }
    }
    internal static void Run(SimulatorViewModel sim)
    {
        AdviceCard buy = new("buy","买右起第2格 空弦","","",["空弦"],3,4,60,null,[]);
        AdviceCard end = new("end","结束经济操作","","",[],0,7,40,null,[]);
        if (CoachDecision.Instruction(buy)!="购买空弦") throw new Exception("Policy");
        var opening = CoachDecision.RankOpening([
            new(["甲"],new() { ["甲"]=["空弦"] }),
            new(["乙"],new() { ["乙"]=["干员甲","干员乙"] })],["空弦"]);
        if (opening[0].Number != 2) throw new Exception("Opening");
        foreach (var gold in new[] { 0, 7 })
        {
            var advice = GameBridge.RunAsync<AdviceReport>(new {
                action="liveAdvice",coach=true,turn=1,units=Array.Empty<CurrentPiece>(),
                shop=new LiveShop(gold,1,4,[new(1,"空弦",false,3,false)])
            });
            while (!advice.IsCompleted) { Dispatcher.UIThread.RunJobs(); Thread.Sleep(10); }
            var result = advice.GetAwaiter().GetResult();
            if (result.CoachPhase is not ("formation" or "spend") ||
                (result.Cards.FirstOrDefault()?.Kind=="end" && result.CoachPhase!="formation") ||
                (result.CoachPhase=="spend" && result.Cards.Length==0))
                throw new Exception("Coach bridge " + result.Text);
        }
        foreach (var value in new[]{"{\"choice\":-1}","{\"choice\":2}","{\"choice\":0,\"action\":1}"})
        {
            try { CoachDecision.Parse(value,2); throw new Exception("Invalid reply accepted"); }
            catch (InvalidDataException) { }
        }
        using var client = new HttpClient(new Stub());
        var live = new CurrentRoster(0,1,[new(-1,0,"空弦",false,"right",[])],Shop:new(7,3,4,[]));
        if (!CoachDecision.UpgradeStatus(new(8,1,1,[]),new("",[],null,null,"spend",7)).Contains("第 7 位") ||
            !CoachDecision.UpgradeStatus(new(0,1,1,[]),new("",[],null,null)).Contains("还差 1 金"))
            throw new Exception("Upgrade visibility");
        CheckTracking(buy);
        var ids=new[]{"11_7","14_7","16_9","13_8","16_3","15_7"}.Select(k=>"enemyeffect_"+k).ToArray();
        var header=ids.SelectMany(id=>new byte[]{0,(byte)id.Length}.Concat(System.Text.Encoding.ASCII.GetBytes(id))).ToArray();
        if(RosterState.ReadDraft(header)?.SequenceEqual(ids)!=true || RosterState.ReadDraft(header[..^1])!=null)
            throw new Exception("Six-card draft framing");
        var intent=new CoachIntent();
        intent.Observe(live);
        intent.RoundKeep.Add(5); intent.Rules[6]=0; intent.Skip.Add("撤回");
        intent.Observe(live with {Round=2});
        if(!intent.Keep.SequenceEqual(new uint[]{6}) || intent.Skip.Count!=0) throw new Exception("Intent scope");
        intent.Observe(live with {Session=1});
        if(intent.Keep.Length>0) throw new Exception("Intent leaked across matches");
        var history = new CoachHistory();
        var baseRoster = live with { Units = [live.Units[0] with { Instance=42 }] };
        history.Observe(baseRoster);
        var placed = baseRoster with { Units = [baseRoster.Units[0] with { Row=1, Col=3 }] };
        var data = System.Text.Json.JsonSerializer.Serialize(history.Observe(placed));
        if (!data.Contains("\"fielded\":[42]")) throw new Exception("Field receipt");
        history.InFormation=true;
        history.Observe(placed with { Units=[placed.Units[0] with { Direction="up" }] });
        if (!history.InFormation) throw new Exception("Formation reset while turning");
        history.Observe(placed with { Shop=placed.Shop! with { Gold=1 } });
        if (history.InFormation) throw new Exception("Stale formation");
        var selected = Task.Run(() => CoachDecision.SelectAsync(live,new("",[buy,end],null,null),
            "deepseek-flash","sk-test",default,client)).GetAwaiter().GetResult();
        if (selected!=1) throw new Exception("Selection");
        var window = new MainWindow(sim,false);
        window.Show();
        var tabs = window.FindControl<TabControl>("WorkspaceTabs")!;
        tabs.SelectedItem = window.FindControl<TabItem>("CoachTab");
        Dispatcher.UIThread.RunJobs();
        using (var shot = window.CaptureRenderedFrame()) shot!.Save("debug/coach-test.png");
        if (window.FindControl<TextBlock>("CoachAction")!.Text!="启动进程" ||
            window.FindControl<CheckBox>("CoachCloud")!.IsChecked==true) throw new Exception("Coach defaults");
        var settings = window.FindControl<SettingsView>("SettingsPage")!;
        if (settings.FindControl<TextBox>("CoachKey")!.PasswordChar!='●') throw new Exception("Secret field");
        void Click(string name) => window.FindControl<Button>(name)!.RaiseEvent(
            new Avalonia.Interactivity.RoutedEventArgs(Button.ClickEvent));
        void Wait(Func<bool> ready)
        {
            var limit=DateTime.UtcNow.AddSeconds(20);
            while (!ready())
            {
                if (DateTime.UtcNow>limit) throw new TimeoutException(window.FindControl<TextBlock>("BountyNote")!.Text);
                Dispatcher.UIThread.RunJobs();
                Thread.Sleep(10);
            }
        }
        Click("BountyButton");
        Wait(()=>window.FindControl<ComboBox>("BountyA")!.ItemCount==47);
        for(int i=0;i<3;i++) window.FindControl<ComboBox>("Bounty"+"ABC"[i])!.SelectedIndex=i;
        Click("CompareBountyButton");
        Wait(()=>window.FindControl<TextBlock>("CoachAction")!.Text!.Contains("选择第"));
        using (var shot = window.CaptureRenderedFrame()) shot!.Save("debug/coach-bounty.png");
        window.FindControl<ComboBox>("BountyTurn")!.SelectedIndex=1;
        Wait(()=>window.FindControl<ComboBox>("BountyA")!.ItemCount==22);
        if (window.FindControl<TextBlock>("CoachAction")!.Text!.Contains("选择第")) throw new Exception("Stale draft");
        window.FindControl<ComboBox>("BountyTurn")!.SelectedIndex=2;
        Wait(()=>window.FindControl<ComboBox>("BountyF")!.ItemCount==25);
        window.FindControl<CheckBox>("Taken2")!.IsChecked=true;
        foreach(int i in new[]{0,1,3,4,5}) window.FindControl<ComboBox>("Bounty"+"ABCDEF"[i])!.SelectedIndex=i;
        Click("CompareBountyButton");
        Wait(()=>window.FindControl<TextBlock>("CoachAction")!.Text!.Contains("选择第"));
        if(window.FindControl<TextBlock>("CoachAction")!.Text!.Contains("第 3 张")) throw new Exception("Occupied bounty");
        using (var six = window.CaptureRenderedFrame()) six!.Save("debug/coach-six.png");
        window.Close();
        Console.WriteLine("Coach tests passed");
    }
}
