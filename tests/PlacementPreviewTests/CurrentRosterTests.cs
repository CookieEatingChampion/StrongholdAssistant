using Avalonia;
using Avalonia.Controls;
using Avalonia.Headless;
using Avalonia.Interactivity;
using Avalonia.Threading;
using Avalonia.VisualTree;
using StrongholdAssistant.Desktop;
using System.Buffers.Binary;

internal static class CurrentRosterTests
{
    private static byte[] Sync(int round)
    {
        // Two copies of the same operator, a third board unit, one reserve, a summon and loose gear.
        byte[] payload = Convert.FromHexString(
            "01001E04030102010000000000000004" +
            "0000001900010000002A008B0000010000001A0000008A000001" +
            "0000001B000001060000010000001C000000D1000001" +
            "00020000002A01380000002B013900000006" +
            "000000190005000300000000001A0002000903000000001B000400050200" +
            "0000001C0000FFF70000000000190004000400030000002B0000FFFF0001");
        payload[3] = (byte)round;
        return payload;
    }

    private static byte[] Packet(byte[] payload, int kind, uint seq = 10)
    {
        var data = new byte[62 + payload.Length];
        data[12] = 8;
        data[14] = 0x45;
        data[23] = 6;
        BinaryPrimitives.WriteUInt16BigEndian(data.AsSpan(16), (ushort)(data.Length-14));
        BinaryPrimitives.WriteUInt16BigEndian(data.AsSpan(34), 6101);
        BinaryPrimitives.WriteUInt16BigEndian(data.AsSpan(36), 51843);
        BinaryPrimitives.WriteUInt32BigEndian(data.AsSpan(38), seq);
        data[46] = 0x50;
        BinaryPrimitives.WriteInt32BigEndian(data.AsSpan(54), payload.Length);
        BinaryPrimitives.WriteInt32BigEndian(data.AsSpan(58), kind);
        payload.CopyTo(data,62);
        return data;
    }

    private static void Replay(string file, SceneView scene, Window window)
    {
        var monitor = scene.Monitor;
        monitor.Stop();
        int best = 0;
        CurrentRoster? previous = null;
        using var input = new FileStream(file, FileMode.Open, FileAccess.Read, FileShare.ReadWrite);
        using var reader = new BinaryReader(input);
        long end = input.Length;
        int frames = 0;
        var links = new List<ushort>();
        string initial = monitor.Status;
        while (input.Position + 12 <= end)
        {
            long pos = input.Position;
            int type = reader.ReadInt32(), length = reader.ReadInt32();
            if (length < 12 || pos + length > end) break;
            if (type == 0x0A0D0D0A) links.Clear();
            if (type == 1) links.Add(reader.ReadUInt16());
            if (type == 6 && length >= 32)
            {
                int index = reader.ReadInt32();
                int prefix = links[index] switch { 1 => 0, 101 => 14, _ => throw new InvalidDataException() };
                input.Position = pos + 20;
                int size = reader.ReadInt32();
                if (size <= 0 || size > 65535 || size > length - 32) break;
                input.Position = pos + 28;
                byte[] frame = new byte[prefix + size];
                if (prefix > 0) frame[12] = 8;
                input.ReadExactly(frame.AsSpan(prefix));
                monitor.Feed(frame);
                var current = monitor.Snapshot().Roster;
                if (!ReferenceEquals(current, previous))
                {
                    scene.RefreshRoster();
                    previous = current;
                    if (current != null && current.Units.Length > 0 && current.Units.Length >= best && current.Units.All(u => u.Elite.HasValue))
                    {
                        best = current.Units.Length;
                        Dispatcher.UIThread.RunJobs();
                        using var rendered = window.CaptureRenderedFrame();
                        rendered!.Save("debug/roster-replay.png");
                        Console.WriteLine($"{current.Turn}: {string.Join(", ", current.Units.Select(u => u.Name))}");
                    }
                }
                frames++;
            }
            input.Position = pos + length;
        }
        if (frames == 0 || (monitor.Status == initial && best == 0)) throw new Exception("Replay missing game traffic");
        Console.WriteLine($"Recorded game traffic: {frames} frames, {monitor.Status}");
        try
        {
            var roster = monitor.Read();
            Console.WriteLine(string.Join(", ", roster.Units.Select(u => $"row={u.Row+1} col={u.Col+1} {u.Direction} known={u.Elite.HasValue}")));
        }
        catch (InvalidDataException) { }
    }

    private static void TestReverseCycle()
    {
        LiveBond[] active = [new("投资人", 100, 2, true), new("奇迹", 325, 2, true)];
        OperatorData gain = new("id","黍",6,["炎","远见"],"",["炎"],["远见"],true,"","",[],GainBonds:["炎","远见"]);
        LiveBond[] partial = [new("炎",999,1,true), new("远见",998,1,true)];
        if (ReverseCycle.Candidates([gain],partial,null,["炎"]).Length != 0 ||
            ReverseCycle.Candidates([gain],partial,null,["远见"]).Length != 1 ||
            ReverseCycle.Candidates([gain],partial,null).Length != 1 ||
            ReverseCycle.Candidates([gain],[partial[0],partial[1] with { Stacks = 999 }],null).Length != 0 ||
            ReverseCycle.Candidates([gain],partial,new(["炎"],null)).Length != 0 ||
            ReverseCycle.Candidates([gain],partial,new(["炎"],new())).Length != 1 ||
            ReverseCycle.Candidates([gain],partial,new(["炎"],new() { ["炎"] = ["黍"] })).Length != 0)
            throw new Exception("Gain pool filtering");
        var cycle = new ReverseCycle();
        var cleanup = new ReverseCycle();
        var existing = new CurrentRoster(1,8,[],1,new(9,6,null,[]),["谢拉格不融冰"],[new(0,"谢拉格不融冰",20)],[20]);
        var drop = existing with { Loose=["谢拉格不融冰","战栗维式重锤"],
            LoosePositions=[new(0,"谢拉格不融冰",20),new(1,"战栗维式重锤",21)],EquipmentIds=[20,21] };
        if (cleanup.Next(existing,active,[]).Op != "refresh" ||
            cleanup.Next(drop,active,[]) is not { Op:"discard", Discard:21 } ||
            cleanup.Accept(cleanup.Next(drop,active,[]),drop,drop with { LoosePositions=[] }) ||
            !cleanup.Accept(cleanup.Next(drop,active,[]),drop,existing))
            throw new Exception("Discard only newly obtained loot and confirm removal");
        var hidden = existing with { Loose=["盟约之币"],LoosePositions=[],Units=[new(-1,0,"黍",false,"",[],10)] };
        cleanup.WaitForCoins(hidden);
        if (cleanup.Next(hidden,active,[]).Op != "refresh") throw new Exception("Resync hidden coin");
        cleanup.Refreshed();
        if (cleanup.Next(hidden,active,[]).Op != "equip") throw new Exception("Recheck after refresh");
        cleanup.WaitForCoins(hidden);
        if (cleanup.Next(hidden with { LoosePositions=[new(1,"盟约之币",22)] },active,[]).Op != "equip")
            throw new Exception("Reappearing coin");
        ReverseMove Plan(CurrentRoster r) => cycle.Next(r, active, [gain]);
        var old = new CurrentPiece(-1,0,"黍",false,"",[],1);
        var shop = new LiveShop(10,6,null,[new(1,"黍",false,4,false)]);
        var start = new CurrentRoster(1,8,[old],1,shop);
        var bought = start with { Units = [old,old with { Instance=2, Col=1 }], Shop = new(6,6,null,[]) };
        if (Plan(start with { Shop = shop with { Gold=9 } }).Op != "refresh" ||
            Plan(start).Op != "buy" || !cycle.Accept(Plan(start),start,bought) || Plan(bought).Sale != 2 ||
            !cycle.Accept(Plan(bought),bought,start)) throw new Exception("10 gold and instance sale");
        var swire = old with { Name="诗怀雅", Instance=3, Col=2 };
        var pair = start with { Units=[old,swire,swire with { Instance=4, Col=3 }],
            Shop=new(9,6,null,[new(2,"诗怀雅",false,3,false)]) };
        var elite = swire with { Elite=true };
        var merged = pair with { Units=[old,elite], Loose=["盟约之币","盟约之币"],
            Shop=new(6,6,null,[],Rewards:[new(1,"缪尔赛思",false,0,false),new(2,"夕",false,0,false),new(3,"黍",false,0,false)]) };
        var bonus = old with { Instance=5, Col=1, Name="夕" };
        var claimed = merged with { Units=[old,elite,bonus], Shop=new(6,6,null,[]) };
        var ready = claimed with { Loose=[], Shop=new(12,6,null,[]) };
        var sold = ready with { Units=[old,bonus], Shop=new(13,6,null,[]) };
        if (Plan(pair).Name != "诗怀雅" || !cycle.Accept(Plan(pair), pair, merged) ||
            Plan(merged) is not { Op:"reward", Slot:2 } || !cycle.Accept(Plan(merged), merged, claimed) ||
            Plan(claimed).Op != "equip" || Plan(ready).Sale != 3 ||
            !cycle.Accept(Plan(ready),ready,sold) || Plan(sold).Sale != 5)
            throw new Exception("Merge, reward, coin and sales");
    }

    private static void TestGreyy()
    {
        const string greyy = ReverseCycle.Greyy, badge = ReverseCycle.Badge;
        const string glove = ReverseCycle.Gloves, scope = ReverseCycle.Scope;
        OperatorData Op(string name, params string[] bonds) =>
            new(name,name,2,bonds,"",bonds,[],true,"","",[]);
        OperatorData[] catalog = [Op(greyy,"精准","灵巧"), Op("甲","炎"), Op("乙","炎","精准"),
            Op("丙","灵巧"), Op("常驻","投资人")];
        LiveBond[] active = [new("投资人",100,2,true),new("奇迹",325,2,true),
            new("炎",900,3,true),new("精准",900,3,true),new("灵巧",900,3,true)];
        var cycle = new ReverseCycle();
        ReverseMove Plan(CurrentRoster r, LiveBond[]? progress = null)
        {
            var bonds = progress ?? active;
            return cycle.Next(r,bonds,ReverseCycle.Candidates(catalog,bonds,null,greyy:true),catalog);
        }
        var resident = new CurrentPiece(-1,1,"常驻",false,"",[glove],1);
        var other = new CurrentPiece(-1,0,"其他",false,"",[],2);
        var initial = new CurrentRoster(1,1,[resident,other],1,new(20,6,null,[new(1,greyy,false,2,false)]));
        if (Plan(initial) is not { Name:greyy, Hold:true } ||
            Plan(initial with { Shop=new(9,6,null,initial.Shop!.Offers) }).Op != "refresh")
            throw new Exception("Greyy safety line");
        var first = new CurrentPiece(-1,2,greyy,false,"",[],3);
        var drawn = initial with { Units=[resident,other,first],Shop=new(18,6,null,[]),
            Loose=[scope],LoosePositions=[new(2,scope,50)],EquipmentIds=[50] };
        if (!cycle.Accept(Plan(initial),initial,drawn) || Plan(drawn) is not { Op:"give",Target:1,Item:50 })
            throw new Exception("Prioritize investment resident");
        var equipped = drawn with { Units=[resident with { Equipment=[glove,scope] },other,first],
            Loose=[],LoosePositions=[] };
        if (!cycle.Accept(Plan(drawn),drawn,equipped) || cycle.Accept(Plan(drawn),drawn,equipped with {
                Units=[resident with { Equipment=[scope,"维式重锤"] },other,first] }) ||
            Plan(equipped).Op != "refresh") throw new Exception("Protected gear");
        var pair = equipped with { Units=[..equipped.Units,first with { Instance=4,Col=3 }],Shop=initial.Shop };
        if (Plan(pair) is not { Name:greyy, Hold:true }) throw new Exception("Greyy triple");
        var cards = equipped with { Loose=[badge],LoosePositions=[new(2,badge,51)],EquipmentIds=[50,51],
            Shop=new(18,6,null,[new(1,"甲",false,2,false),new(2,"乙",false,2,false)]) };
        var chosen = cards with { Units=[..cards.Units,new(-1,3,"乙",false,"",[],5)],
            Shop=new(16,6,null,[new(1,"甲",false,2,false)]) };
        if (Plan(cards) is not { Name:"乙",Receiver:true } || !cycle.Accept(Plan(cards),cards,chosen) ||
            Plan(chosen) is not { Op:"give",Target:5,Item:51 }) throw new Exception("Best badge target");
        var consumed = chosen with { Loose=[],LoosePositions=[],EquipmentIds=[50] };
        var multiple = chosen with { Loose=[badge,badge], LoosePositions=[new(2,badge,51),new(1,badge,52)],EquipmentIds=[50,51,52] };
        if (cycle.Accept(Plan(multiple),multiple,multiple) ||
            !cycle.Accept(Plan(multiple),multiple,chosen) ||
            Plan(chosen) is not { Op:"give", Target:5, Item:51 })
            throw new Exception("Wait for one badge to disappear, then use the other on the same operator");
        if (!cycle.Accept(Plan(chosen),chosen,consumed) || Plan(consumed).Op != "refresh" ||
            Plan(consumed,active.Select(b => b.Name is "炎" or "精准" ? b with { Stacks=999 } : b).ToArray())
                is not { Op:"sell",Sale:5 }) throw new Exception("Keep one recipient until capped");
        if (ReverseCycle.Candidates(catalog,active.Select(b => b with { Stacks=999 }).ToArray(),null,greyy:true).Length != 0)
            throw new Exception("Stop buying Greyy when capped");
    }

    private static void TestTerminal()
    {
        LiveBond[] active = [new("投资人",100,2,true),new("奇迹",328,2,true),new("精准",200,2,true)];
        OperatorData op = new("id","甲",2,["精准"],"",[],[],true,"","",[]);
        var grey = op with { Name=ReverseCycle.Greyy };
        var aosta = op with { Name="奥斯塔",GainBonds=[] };
        if (ReverseCycle.Candidates([op,grey,aosta],active,null) is not [{ Name:"奥斯塔" }] ||
            ReverseCycle.Candidates([op,grey,aosta],[active[0],active[1] with { Stacks=329 },active[2]],null,greyy:true)
                is not [{ Name:ReverseCycle.Greyy }]) throw new Exception("Opt-in Greyy / miracle boundary");
        var resident = new CurrentPiece(-1,2,"常驻",false,"",["一","二"],12);
        var seed = new CurrentRoster(1,1,[resident],1,new(20,6,null,[new(1,ReverseCycle.Mimic,true,4,false)]));
        var regular = new ReverseCycle();
        var mimic = new ReverseCycle(mimic:true);
        var item = mimic.Next(seed,active,[]);
        if (regular.Next(seed,active,[]).Op != "refresh" || item.Gear != ReverseCycle.Mimic ||
            mimic.Accept(item,seed,seed with { Shop=new(16,6,null,[]) }) ||
            !mimic.Accept(item,seed,seed with { Shop=new(16,6,null,[]), EquipmentIds=[40],
                LoosePositions=[new(0,ReverseCycle.Mimic,40)] })) throw new Exception("Mimic item receipt");
        var gear = seed with { EquipmentIds=[31], LoosePositions=[new(0,ReverseCycle.Scope,31)] };
        if (regular.Next(gear,active,[],[op]) is not { Op:"discard", Discard:31 } ||
            new ReverseCycle().Next(gear,active,[],[op]).Op == "discard") throw new Exception("Discard new gear only");
        TerminalGoal[] goals = [new("甲",12)];
        var plan = new ReverseCycle(goals:goals) { Map=new("map","",9,
            Enumerable.Range(0,36).Select(i => new TileData(i/9,i%9,"","",false,true,"")).ToArray(),"") };
        var board = new CurrentPiece(0,3,"场上",false,"",[],13);
        var first = new CurrentPiece(-1,3,"甲",false,"",[],22);
        var start = seed with { Units=[board], Shop=new(18,6,null,[new(1,"甲",false,3,false)]) };
        var one = seed with { Units=[board,first],Shop=new(15,6,null,[]) };
        var deployed = one with { Units=[board,first with {Row=1}] };
        var pair = start with { Units=[..deployed.Units,first with {Instance=23}] };
        var merged = deployed with { Units=[board,first with {Row=1,Elite=true}],
            Shop=new(12,6,null,[],Rewards:[new(1,"乙",false,0,false)]) };
        var reward = merged with { Units=[..merged.Units, first with {Name="乙",Instance=24}], Shop=new(12,6,null,[]) };
        ReverseMove Step(CurrentRoster r) => plan.Next(r,active,[],[op]);
        if (ReverseCycle.Missing(goals,pair)["甲"] != 1 || ReverseCycle.Missing(goals,merged)["甲"] != 0 ||
            !plan.Accept(Step(start),start,one) || Step(one) is not {Op:"deploy",Row:1,Col:3} ||
            !plan.Accept(Step(one),one,deployed) || Step(pair) is not {Terminal:true} ||
            !plan.Accept(Step(pair),pair,merged) || Step(merged).Op != "reward" ||
            !plan.Accept(Step(merged),merged,reward) || Step(reward) is not {Op:"sell",Sale:24})
            throw new Exception("Terminal deployment, merge and reward-only sale");
    }

    private static void TestSwireCoins()
    {
        var state = new RosterState();
        var packet = Sync(4);
        int index = packet.AsSpan().IndexOf(Convert.FromHexString("0000002B0139")) + 4;
        BinaryPrimitives.WriteUInt16BigEndian(packet.AsSpan(index), 331);
        state.Accept(true,306,packet);
        var normal = state.Read();
        BinaryPrimitives.WriteUInt16BigEndian(packet.AsSpan(index), 370);
        state.Accept(true,306,packet);
        if (normal.UpgradedCoins != 0 || state.Read().UpgradedCoins != 1 || normal.Matches(state.Read()))
            throw new Exception("Coin upgrade must invalidate the previous snapshot");

        var cycle = new ReverseCycle();
        ReverseMove Plan(CurrentRoster r) => cycle.Next(r,
            [new("投资人",100,2,true),new("奇迹",325,2,true)],[]);
        var basic = new CurrentPiece(-1,0,"诗怀雅",false,"",[],10);
        var elite = new CurrentPiece(1,1,"诗怀雅",true,"",["装备"],11);
        var offer = new ShopOffer(1,"诗怀雅",false,3,false);
        var start = new CurrentRoster(1,4,[basic,elite],1,new(9,6,null,[offer]),["盟约之币"]);
        var delayed = new ReverseCycle();
        ReverseMove Defer(CurrentRoster r) => delayed.Next(r,
            [new("投资人",100,2,true),new("奇迹",325,2,true)],[]);
        var full = basic with { Name="云迹", Instance=7, Equipment=["精准狙击镜","灵巧涡轮手套"] };
        var wait = start with { Units=[full],Shop=new(14,6,null,[]) };
        var found = wait with { Shop=new(14,6,null,[offer]) };
        var got = wait with { Units=[full,basic],Shop=new(11,6,null,[]),Loose=["盟约之币","盟约之币"] };
        var usedOne = got with { Loose=["盟约之币"],Shop=new(13,6,null,[]) };
        var usedAll = usedOne with { Loose=[],Shop=new(14,6,null,[]) };
        if (Defer(wait).Op != "refresh" || Defer(found) is not { Op:"buy", Hold:true } ||
            !delayed.Accept(Defer(found),found,got) || Defer(got).Op != "equip" ||
            !delayed.Accept(Defer(got),got,usedOne) || Defer(usedOne).Op != "equip" ||
            !delayed.Accept(Defer(usedOne),usedOne,usedAll) || Defer(usedAll).Op != "refresh" ||
            !delayed.Initialized) throw new Exception("Defer startup coins until new Swire has room");
        LiveBond[] economy = [new("投资人",100,2,true),new("奇迹",325,2,true)];
        if (ReverseSteps.Next(wait,economy) != "refresh" || ReverseSteps.Next(found,economy) != "buy" ||
            ReverseSteps.Next(got,economy) != "equip") throw new Exception("50 gold full equipment");
        var clean = start with { Loose=[],Shop=new(10,6,null,[offer]) };
        var one = clean with { Units=[elite],Shop=new(11,6,null,[offer]) };
        var empty = clean with { Units=[],Shop=new(12,6,null,[offer]) };
        if (Plan(start).Op != "equip" || !cycle.Accept(Plan(start),start,clean) ||
            Plan(clean).Sale != 10 || !cycle.Accept(Plan(clean),clean,one) ||
            Plan(one).Sale != 11 || !cycle.Accept(Plan(one),one,empty) ||
            Plan(empty).Op != "buy" || !cycle.Initialized) throw new Exception("Swire startup cleanup");
        var first = start with { Units=[basic],Shop=new(9,6,null,[]) };
        if (!cycle.Accept(Plan(empty),empty,first) || Plan(first).Op != "refresh" ||
            Plan(first with { UpgradedCoins=1 }).Op != "equip" ||
            Plan(first with { Shop=new(2,6,null,[]) }).Op != "equip")
            throw new Exception("Only bank a single ordinary coin when affordable");
        var next = first with { Shop=new(9,6,null,[offer]) };
        var second = first with { Units=[basic,basic with { Instance=12,Col=1 }],Shop=new(6,6,null,[]),UpgradedCoins=1 };
        var used = second with { Loose=[],UpgradedCoins=0,Shop=new(8,6,null,[]) };
        if (Plan(next).Op != "buy" || !cycle.Accept(Plan(next),next,second) ||
            Plan(second).Op != "equip" || !cycle.Accept(Plan(second),second,used) || Plan(used).Op != "refresh")
            throw new Exception("Consume merged coin once, retain pair");
    }

    private static void TestPurchaseRecovery()
    {
        const string name = "诗怀雅";
        ShopOffer card = new(4,name,false,3,false);
        var before = new CurrentRoster(1,14,[],9,new(11,6,null,[card]));
        var purchase = new ReversePurchase(before,"buy",4,name,1000);
        if (purchase.Due(before,1199) != 0 || purchase.Due(before with { Time=2 },1200) != 1)
            throw new Exception("Wait 200ms for first receipt");
        purchase.Sent(1240);
        if (purchase.Due(before,1489) != 0 || purchase.Due(before,1490) != 2)
            throw new Exception("Wait 250ms after single click");
        purchase.Sent(1600);
        if (purchase.Deadline != 3100 || purchase.Due(before,2100) != 0)
            throw new Exception("Purchase retry limit");
        var added = before with { Units=[new(-1,0,name,false,"",[],10)] };
        CurrentRoster?[] changed = [null, before with { Round=15 }, before with { Session=10 }, added,
            before with { Shop=new(8,6,null,[card]) }, before with { Shop=new(11,6,null,[]) },
            before with { Shop=new(11,6,null,[card with {Name="黍"}]) },
            before with { Shop=new(11,6,null,[],Rewards:[card]) },
            before with { Loose=[ReverseSteps.Coin] }];
        foreach (var partial in changed)
        {
            var guard = new ReversePurchase(before,"buy",4,name,0);
            if (guard.Due(partial,100) != 0 || guard.Due(before,210) != 0)
                throw new Exception("Partial receipt must permanently disarm purchase retry");
        }
        var reward = before with { Shop=new(11,6,null,[],Rewards:[card with {Slot=2,Price=0}]) };
        var claim = new ReversePurchase(reward,"reward",2,name,0);
        if (claim.Due(reward,200) != 1 || claim.Due(before,201) != 0 || claim.Due(reward,500) != 0 ||
            new ReversePurchase(before,"sell",4,name,0).Due(before,220) != 0 ||
            new ReversePurchase(before,"buy",3,name,0).Due(before,220) != 0)
            throw new Exception("Only a matching card in the original panel may be retried");
        var cycle = new ReverseCycle();
        var buy = new ReverseMove("buy",4,name);
        if (cycle.Accept(buy,before,added) ||
            !cycle.Accept(buy,before,added with { Shop=new(11,6,null,[]) }))
            throw new Exception("Delayed card removal with unchanged gold");
    }

    private static void TestDirectAndMimic()
    {
        const string mimic = ReverseCycle.Mimic;
        LiveBond[] bonds = [new("投资人",100,2,true),new("奇迹",329,2,true),new("远见",998,2,true)];
        var geometry = new ReverseGeometry(.9,0,0,true,0,3,5);
        var basic = new CurrentPiece(-1,0,"诗怀雅",false,"",[],11);
        var roster = new CurrentRoster(1,2,[basic],1,new(8,6,null,[]),[mimic],[new(0,mimic,90)],[90]);
        var sale = new ReverseMove("sell",0,basic.Name,Sale:11);
        if (geometry.Locate(1280,720,roster,"sell",0,sale).Start is not [966,461] ||
            (geometry with { RightFirst=false }).Locate(1280,720,roster,"sell",0,sale).Start is not [240,461] ||
            geometry.Locate(1600,900,roster,"refresh",0,null).Start is not [1508,608] ||
            geometry.Locate(1280,720,roster,"reward",2,null).Start is not [895,616])
            throw new Exception("Direct client coordinates");
        foreach (var name in new[] {"诗怀雅","黍","逻各斯"})
        {
            var cycle = new ReverseCycle(mimic:true);
            var pair = roster with { Units=[basic with { Name=name }, basic with { Name=name,Instance=12,Col=2 }] };
            var move = cycle.Next(pair,bonds,[]);
            var drag = geometry.Locate(1280,720,pair,"give",0,move);
            var merged = pair with { Units=[pair.Units[0] with {Elite=true}],Loose=[],LoosePositions=[],EquipmentIds=[],
                Shop=new(8,6,null,[],Rewards:[new(1,"乙",false,0,false)]) };
            var rewarded = merged with { Units=[..merged.Units,basic with {Name="乙",Instance=15,Col=1}], Shop=roster.Shop };
            if (move is not {Op:"give", Gear:mimic, Target:11, Item:90} || drag.Start is not [872,401] ||
                drag.End is not [1036,608] || cycle.Accept(move,pair,merged with {EquipmentIds=[90]}) ||
                !cycle.Accept(move,pair,merged) || cycle.Next(merged,bonds,[]).Op != "reward" ||
                !cycle.Accept(cycle.Next(merged,bonds,[]),merged,rewarded) ||
                cycle.Next(rewarded,bonds,[]) is not {Op:"sell",Sale:11})
                throw new Exception("Mimic did not merge and queue elite " + name);
            var sold = rewarded with { Units=[rewarded.Units[1]], Shop=new(9,6,null,[]) };
            if (!cycle.Accept(cycle.Next(rewarded,bonds,[]),rewarded,sold) || cycle.Next(sold,bonds,[]).Sale != 15)
                throw new Exception("Mimic reward sale");
            var offered = pair with { Loose=[],LoosePositions=[],EquipmentIds=[], Shop=new(10,6,null,[new(1,mimic,true,4,false)]) };
            if (new ReverseCycle(mimic:true).Next(offered,bonds,[]) is not {Op:"buy",Gear:mimic})
                throw new Exception("Affordable mimic for existing pair");
        }
        var tight = new ReverseCycle(mimic:true);
        var oneFree = roster with { Units=[..Enumerable.Range(1,8).Select(i =>
            new CurrentPiece(-1,i,"其他",false,"",[],(uint)i)),basic with {Name="黍"}],
            Shop=new(8,6,null,[new(1,"黍",false,2,false)]) };
        var full = oneFree with { Units=[..oneFree.Units,basic with {Name="黍",Col=9,Instance=12}], Shop=new(6,6,null,[]) };
        OperatorData[] eligible = [new("id","黍",5,["远见"],"",[],[],true,"","",[])];
        var buy = tight.Next(oneFree,bonds,eligible);
        if (!buy.Hold || !tight.Accept(buy,oneFree,full) ||
            tight.Next(full,bonds,eligible) is not { Op:"give", Gear:mimic, Name:"黍" })
            throw new Exception("Last slot with a spare mimic must merge immediately");
        var capped = roster with { Units=[basic with {Name="黍"},basic with {Name="黍",Instance=12,Col=1}] };
        if (new ReverseCycle(mimic:true).Next(capped,[bonds[0],bonds[1],bonds[2] with {Stacks=999}],[]).Op == "give" ||
            new ReverseCycle().Next(capped,bonds,[]).Op == "give")
            throw new Exception("Mimic cap or disabled");
    }

    private static void TestIncomeHands()
    {
        if (ReverseAfa.Read(false,"X") is not { Valid:true, Keys:null } ||
            ReverseAfa.Read(true," ").Valid || ReverseAfa.Read(true,"!F4").Valid ||
            ReverseAfa.Read(true," f2 ").Keys is not [113]) throw new Exception("AFA opt-in");
        if (ReverseAfa.Parse("x") is not [88] || ReverseAfa.Parse("^F2") is not [17,113] ||
            ReverseAfa.Parse("Numpad7") is not [103] || ReverseAfa.Parse("!F4") != null ||
            ReverseAfa.Parse("bogus") != null) throw new Exception("AFA key parsing");
        const string swire = "诗怀雅", logos = "逻各斯", shu = "黍";
        var cycle = new ReverseCycle();
        OperatorData[] eligible = new[] {logos,shu,"灰喉"}.Select(n =>
            new OperatorData(n,n,6,["远见"],"",[],[],true,"","",[])).ToArray();
        ReverseMove Plan(CurrentRoster r,int layers = 998) => cycle.Next(r,
            [new("投资人",100,2,true),new("奇迹",325,2,true),new("远见",layers,2,true)],eligible);
        CurrentRoster Hand(int spaces, string[] cards, params string[] shop)
        {
            var names = Enumerable.Repeat("其他", 10-spaces).Concat(cards);
            return new(1,1,names.Select((n,i) => new CurrentPiece(-1,i,n,false,"",[],(uint)i+1)).ToArray(),1,
                new(8,6,null,shop.Select((n,i) => new ShopOffer(i+1,n,false,3,false)).ToArray()));
        }
        Plan(Hand(5,[])); // Complete startup before testing retained hands.
        var five = Hand(5,[swire,swire,logos,shu],logos);
        if (Plan(five) is not { Op:"buy", Name:logos, Hold:true } ||
            Plan(Hand(5,[logos,logos,shu,shu],swire)) is not { Op:"buy", Hold:false } ||
            Plan(Hand(5,[shu,shu,logos,swire],swire)) is not { Op:"buy", Name:swire, Hold:true } ||
            Plan(Hand(7,[swire,swire,logos,logos,shu],shu)) is not { Op:"buy", Name:shu, Hold:true } ||
            Plan(Hand(5,[shu,shu,logos,logos],logos,shu,swire)).Name != logos ||
            Plan(Hand(5,[],shu,logos,swire)).Name != swire ||
            Plan(Hand(2,[],swire)) is not { Op:"buy", Hold:false } ||
            Plan(Hand(2,[swire],swire)) is not { Op:"buy", Hold:false } ||
            Plan(Hand(5,[],"灰喉")).Op != "refresh" ||
            Plan(Hand(5,[],shu,logos),999).Op != "refresh") throw new Exception("Vision hand ranking");
        var rich = Hand(1,[],"灰喉") with { Shop=new(15,6,null,[new(1,"灰喉",false,3,false)]) };
        if (Plan(rich) is not { Op:"buy", Name:"灰喉", Hold:false })
            throw new Exception("Last slot must also trade non-income candidates");
        const string grey = ReverseCycle.Greyy;
        var stuck = Hand(3,[grey,grey],swire);
        eligible = [..eligible, eligible[0] with { Name=grey }];
        LiveBond[] economy = [new("投资人",100,2,true),new("奇迹",325,2,true),new("远见",998,2,true)];
        var nine = Hand(5,[logos,shu,swire,logos]) with { Shop=new(9,6,null,[new(3,swire,false,3,false)]) };
        var filled = Hand(5,[logos,shu,swire,logos,swire]) with { Shop=new(6,6,null,[]) };
        var purchase = Plan(nine);
        if (!purchase.Hold || !cycle.Accept(purchase,nine,filled) ||
            Plan(filled) is not {Op:"sell",Name:shu,Sale:7} ||
            Plan(Hand(5,[shu,shu,swire,swire,logos])) is not {Op:"sell",Name:logos} ||
            Plan(Hand(5,[logos,logos,swire,shu,shu])) is not {Op:"sell",Name:swire})
            throw new Exception("Rank the entire hand after the last purchase");
        cycle = new ReverseCycle();
        Plan(Hand(5,[]));
        const string mimic = ReverseCycle.Mimic;
        foreach (var target in new[]{logos,swire,shu})
        {
            var auto = new ReverseCycle(mimic:true);
            auto.Next(Hand(5,[]),economy,eligible);
            var hand = (target == logos ? nine : Hand(5,[target,target,logos,logos])) with
                { Shop=new(9,6,null,[new(1,mimic,true,4,false)]) };
            var received = hand with { Shop=new(5,6,null,[]),Loose=[mimic],LoosePositions=[new(0,mimic,90)],EquipmentIds=[90] };
            var take = auto.Next(hand,economy,eligible);
            var expected = target == shu ? logos : target;
            if (take is not {Op:"buy",Gear:mimic} || !auto.Accept(take,hand,received) ||
                auto.Next(received,economy,eligible) is not { Op:"give",Item:90 } drag || drag.Name != expected ||
                auto.Next(hand with {Units=Hand(5,[shu,shu]).Units},economy,eligible).Op != "refresh")
                throw new Exception("Immediate low-gold mimic purchase and use " + target);
        }
        var mixed = new ReverseCycle(mimic:true, goals:[new(swire)]);
        var dual = Hand(5,[swire,swire,logos,logos]) with { Shop=new(9,6,null,[new(1,mimic,true,4,false)]) };
        var stock = dual with { Shop=new(5,6,null,[]),Loose=[mimic],LoosePositions=[new(0,mimic,90)],EquipmentIds=[90] };
        if (mixed.Next(dual,economy,eligible).Gear != mimic ||
            mixed.Next(stock,economy,eligible) is not {Op:"give",Name:logos,Terminal:false})
            throw new Exception("Low-gold mimic must go to the income pair before a terminal pair");
        var targeted = new ReverseCycle(["远见"]);
        if (targeted.Next(Hand(5,[swire],swire,logos),economy,[eligible[0]]) is not { Op:"buy", Name:logos } ||
            new ReverseCycle(["远见"]).Next(Hand(5,[swire],swire),[..economy[..2],economy[2] with { Stacks=999 }],[]).Op != "done")
            throw new Exception("Targeted cycle must leave unselected Swire alone");
        var temporary = Plan(stuck,999);
        var bought = Hand(3,[grey,grey,swire]) with { Shop=new(5,6,null,[]),Loose=[ReverseSteps.Coin] };
        if (Plan(Hand(3,[grey,grey],grey),999) is not { Op:"buy", Name:grey, Hold:true } ||
            temporary is not { Op:"buy", Name:swire, Hold:false } || !cycle.Accept(temporary,stuck,bought) ||
            Plan(bought,999).Op != "equip" ||
            Plan(bought with { Loose=[] },999) is not { Op:"sell", Name:swire, Sale:10 })
            throw new Exception("Last bench slot at eight gold");
        cycle = new ReverseCycle();
        var first = Hand(5,[],logos);
        var second = Hand(5,[logos],logos) with { Shop=new(6,6,null,[]) };
        if (!cycle.Accept(Plan(first),first,second) || Plan(second).Op != "refresh" ||
            Plan(second,999) is not { Op:"sell", Name:logos }) throw new Exception("Vision cap sale");
        var pair = Hand(5,[logos,logos],logos);
        var elite = pair with { Units=[..pair.Units.Take(5),pair.Units[5] with { Elite=true }],
            Shop=new(6,6,null,[],Rewards:[new(1,"夕",false,0,false)]) };
        if (!cycle.Accept(Plan(pair),pair,elite) || Plan(elite).Op != "reward" ||
            Plan(elite with { Shop=new(6,6,null,[]) }) is not { Op:"sell", Name:logos })
            throw new Exception("Logos elite reward");
    }

    private static void TestReverseSteps()
    {
        var permissions = new ReversePermissions(false, false, true, true, true);
        if (!permissions.Mismatch || !permissions.CanRestart ||
            (permissions with { Game = false }).CanRestart ||
            (permissions with { Worker = null }).Mismatch ||
            (permissions with { Assistant = true }).CanRestart ||
            ReversePermissions.RestartInfo() is not { UseShellExecute: true, Verb: "runas" })
            throw new Exception("Reverse permission checks");
        var offer = new ShopOffer(5, "诗怀雅", false, 3, false);
        var before = new CurrentRoster(1, 8, [], 22, new(5, 6, null, [offer]));
        var refreshed = before with { Shop = new(5, 6, null, []) };
        var swire = new CurrentPiece(-1, 3, "诗怀雅", false, "", []);
        var bought = before with { Shop = new(2, 6, null, []), Units = [swire], Loose = ["盟约之币"] };
        var duplicate = before with { Units = [swire] };
        var merged = bought with { Units = [swire with { Row = 1, Elite = true }] };
        if (ReverseSteps.Slot("buy", duplicate) != 5 ||
            !ReverseSteps.Confirmed("buy", duplicate, merged) ||
            ReverseSteps.Confirmed("buy", duplicate, duplicate with { Shop = new(2, 6, null, [offer]) }))
            throw new Exception("Repeat purchase or merge confirmation");
        var equipped = bought with { Shop = new(4, 6, null, []), Loose = [] };
        if (ReverseSteps.Slot("refresh", before) != 0 || ReverseSteps.Slot("buy", before) != 5 ||
            ReverseSteps.Slot("equip", bought) != 3 || ReverseSteps.Slot("sell", equipped) != 3 ||
            !ReverseSteps.Confirmed("buy", before, bought) ||
            !ReverseSteps.Confirmed("equip", bought, equipped) ||
            !ReverseSteps.Confirmed("sell", equipped, refreshed) ||
            ReverseSteps.Confirmed("sell", equipped, refreshed with { Round = 9 }))
            throw new Exception("Single step planning and verification");
        LiveBond[] active = [new("投资人", 100, 2, true), new("奇迹", 325, 2, true)];
        var spare = swire with { Name = "宴", Equipment = ["装备"], Col = 2 };
        var full = swire with { Equipment = ["装备", "装备"] };
        var multiple = bought with { Units = [full, swire with { Row = 0, Elite = true }, spare] };
        if (ReverseSteps.Slot("equip", multiple) != 2 ||
            ReverseSteps.Slot("equip", bought with { Units = [spare with { Row = 1 }] }) != 2 ||
            ReverseSteps.Next(multiple, active) != "equip" ||
            ReverseSteps.Next(multiple with { Loose = [] }, active) != "sell" ||
            !ReverseSteps.Confirmed("sell", multiple, equipped) ||
            ReverseSteps.Next(equipped, active) != "sell" ||
            ReverseSteps.Next(refreshed, active) != "refresh" ||
            ReverseSteps.Next(before, active) != "buy" ||
            ReverseSteps.Next(refreshed with { Shop = new(50,6,null,[]) }, active) != null)
            throw new Exception("Coin recipient or economy order");
        var cycle = refreshed with { Shop = new(3, 6, null, []) };
        int moves = 0;
        while (ReverseSteps.Next(cycle, active) is string op)
        {
            if (++moves > 300) throw new Exception("Cycle failed to stop");
            ReverseSteps.Slot(op, cycle);
            int gold = cycle.Shop!.Gold;
            var next = op switch
            {
                "refresh" => cycle with { Shop = new(gold, 6, null, [offer]) },
                "buy" => cycle with { Shop = new(gold-3, 6, null, []), Units = [swire],
                    Loose = [ReverseSteps.Coin, ReverseSteps.Coin] },
                "equip" => cycle with { Shop = new(gold+cycle.Loose!.Length, 6, null, []), Loose = cycle.Loose[1..] },
                "sell" => cycle with { Shop = new(gold+1, 6, null, []), Units = [] },
                _ => throw new Exception(op)
            };
            // 刷新不再要求商店内容变化；其余动作仍需确认。
            if (op != "refresh" && !ReverseSteps.Confirmed(op, cycle, next)) throw new Exception("Unconfirmed " + op);
            cycle = next;
        }
        if (cycle.Shop!.Gold != 50 || moves != 235) throw new Exception("50 gold target");
        try { ReverseSteps.Next(before, []); throw new Exception("Missing bonds"); }
        catch (InvalidOperationException) { }
        try { ReverseSteps.Slot("equip", bought with { Units = [full] }); throw new Exception("Full gear"); }
        catch (InvalidOperationException) { }
        try { ReverseSteps.Slot("sell", before); throw new Exception("No Swire"); }
        catch (InvalidOperationException) { }
    }

    private static void TestSessionData()
    {
        byte[] group = [0,1,0,7,.."yanShip"u8,0,2,0,0,0,1];
        byte[] room = [..new byte[8],5,0,0,0,6,.."mode_1"u8,0,2,0,..group,1,..group];
        using var listener = new RosterMonitor();
        var frame = Packet(room,802);
        BinaryPrimitives.WriteUInt16BigEndian(frame.AsSpan(34),6001);
        listener.Feed(frame);
        if (listener.Progress.Candidates.Length != 2 || listener.Progress.Bans != null)
            throw new Exception("Prematch choices must not apply");
        byte[] header = [0,6,.."mode_1"u8,0,17,.."act3autochess_m01"u8,0,0,0,0,0,0,0,9,0,0,1,0,7,.."yanShip"u8,..group];
        var handshake = Packet([], 0)[..54];
        BinaryPrimitives.WriteUInt16BigEndian(handshake.AsSpan(16), 40);
        handshake[47] = 0x12;
        listener.Feed(handshake);
        var matchFrame = Packet(header, 300, 11);
        const int split = 59;
        var firstPart = matchFrame[..split];
        BinaryPrimitives.WriteUInt16BigEndian(firstPart.AsSpan(16), (ushort)(firstPart.Length - 14));
        listener.Feed(firstPart);
        if (listener.Progress.Bans != null) throw new Exception("Incomplete match frame applied");
        byte[] SliceFrame(int start, int end)
        {
            var segment = matchFrame[..54].Concat(matchFrame[start..end]).ToArray();
            BinaryPrimitives.WriteUInt16BigEndian(segment.AsSpan(16), (ushort)(segment.Length - 14));
            BinaryPrimitives.WriteUInt32BigEndian(segment.AsSpan(38), (uint)(11 + start - 54));
            return segment;
        }
        const int thirdStart = split + 13;
        var tail = SliceFrame(thirdStart, matchFrame.Length);
        listener.Feed(tail);
        listener.Feed(tail);
        if (listener.Progress.Bans != null) throw new Exception("Out-of-order tail applied before missing segment");
        listener.Feed(SliceFrame(split, thirdStart));
        if (listener.Progress.Candidates.Length != 0 || listener.Progress.Bans?.Exclusions?["炎"] is not ["折光"])
            throw new Exception("Final bans with duplicate variants");
        var tracker = new SessionTracker();
        string? key = listener.Progress.Key;
        if (tracker.Observe(null,0,key) != SessionAction.NewMatch ||
            tracker.Observe(MatchPhase.Prep,1,key) != SessionAction.Follow ||
            tracker.Observe(null,0) != SessionAction.Hold ||
            tracker.Observe(MatchPhase.Prep,1,key) != SessionAction.Follow ||
            tracker.Observe(MatchPhase.Prep,3,key + "2") != SessionAction.NewMatch)
            throw new Exception("Reconnect or same-map restart");
        using var settlement = new RosterMonitor();
        var prep = Packet(Sync(15), 306);
        settlement.Feed(prep);
        uint terminalSeq = 10 + (uint)prep.Length - 54;
        var waveEnd = Packet([], 311, terminalSeq);
        settlement.Feed(waveEnd);
        if (settlement.TryTakeMatchEnd()) throw new Exception("Wave settlement ended the match");
        terminalSeq += (uint)waveEnd.Length - 54;
        settlement.Feed(Packet([0,7,0,0,0,0,0,0,0,0,0], 302, terminalSeq));
        if (settlement.Progress.Phase != MatchPhase.Result || !settlement.TryTakeMatchEnd() ||
            settlement.TryTakeMatchEnd() || settlement.Snapshot().Roster != null)
            throw new Exception("Terminal settlement without TCP close");

        var state = new RosterState();
        var sync = Sync(4);
        var table = new List<byte> { 0,26 };
        for (byte id = 1; id <= 26; id++) table.AddRange([1,1,7,0,0,id,4]);
        state.Accept(true,306,[..sync,..table]);
        if (state.Progress.Bonds.Length != 26 || state.Progress.Bonds[0] != new LiveBond("炎",263,4,true) ||
            state.Read().LoosePositions is not [{ Col: 1 }] || state.Read().Loose?.Length != 1 || state.Read().Units.Sum(u => u.Equipment.Length) != 1)
            throw new Exception("Full bond table or equipment partition");
        long previousSession = state.Read().Session;
        typeof(RosterState).GetField("activity", System.Reflection.BindingFlags.Instance | System.Reflection.BindingFlags.NonPublic)!
            .SetValue(state, RosterState.Now - 15000);
        if (state.Latest != null) throw new Exception("Quiet roster still actionable");
        state.Accept(true,1,[]);
        if (state.Latest != null || state.Round != 4 || state.Progress.Bonds.Length != 26)
            throw new Exception("Heartbeat revived stale board or cleared match");
        state.Accept(true,306,[..sync,..table]);
        if (state.Read().Session != previousSession) throw new Exception("Quiet match silently restarted");
        byte[] receipt = [2,0,6,..sync[^60..],0,1,0,0,9,0,0,1,2];
        state.Accept(true,328,receipt);
        if (state.Progress.Bonds[0].Stacks != 263) throw new Exception("Other seat");
        receipt[0] = 1;
        state.Accept(true,328,receipt);
        if (state.Progress.Bonds.Length != 26 || state.Progress.Bonds.Single(b => b.Name == "炎") != new LiveBond("炎",9,2,false))
            throw new Exception("Incremental bond patch");
        var battle = new List<byte> {0,4};
        foreach (byte seat in new byte[] {3,2,1,4})
        {
            table[4] = seat;
            battle.AddRange([seat,0,0,0,0,..table]);
        }
        state.Accept(true,379,battle.ToArray());
        if (state.Progress.Bonds[0].Stacks != 257) throw new Exception("Battle seat");
        state.Accept(true,300,header);
        if (state.Progress.Bonds.Length != 0 || state.Latest != null) throw new Exception("Old session retained");
        var diagnostics = new List<string>();
        state.OpeningDiagnostic += diagnostics.Add;
        state.Accept(true,300,header[..^1]);
        if (state.Progress.Bans?.Exclusions != null) throw new Exception("Truncated ban data");
        if (!diagnostics.Any(s => s.Contains("收到开局帧 300")) ||
            !diagnostics.Any(s => s.Contains("已解析禁用盟约")) ||
            !diagnostics.Any(s => s.Contains("禁用干员明细缺失")))
            throw new Exception("Missing opening parser diagnostics");
        diagnostics.Clear();
        state.Accept(true,300,[]);
        if (!diagnostics.Any(s => s.Contains("无法识别模式字段")))
            throw new Exception("Missing invalid opening header diagnostic");
        diagnostics.Clear();
        state.Reset("test");
        state.Accept(true,306,sync);
        if (!diagnostics.Any(s => s.Contains("尚未收到完整开局帧 300")))
            throw new Exception("Missing first round without opening diagnostic");
    }

    internal static void Run(SimulatorViewModel sim, Action<Func<bool>> until)
    {
        byte[] waveHeader = [0, 0, 17, .. "enemy_1422_lrsldr"u8, 0, 3, 5, 0];
        if (!RosterState.ReadPreview(waveHeader, 5).SequenceEqual([new EnemyBatch("enemy_1422_lrsldr", 0, 3)]) ||
            RosterState.ReadPreview(waveHeader, 4).Length != 0 ||
            RosterState.ReadPreview(waveHeader.AsSpan(0, waveHeader.Length - 1), 5).Length != 0 ||
            RosterState.ReadPreview([..waveHeader, ..waveHeader], 5).Length != 0)
            throw new Exception("Invalid current wave waveHeader");
        if (Environment.GetEnvironmentVariable("SA_TEST_LISTENER") == "1")
        {
            using var probe = new RosterMonitor();
            probe.Start();
            Thread.Sleep(5500);
            Console.WriteLine("Local game monitor: " + probe.Status);
            probe.Stop();
        }

        using var segments = new RosterMonitor();
        var parts = Packet(Sync(4),306);
        var first = parts[..79];
        BinaryPrimitives.WriteUInt16BigEndian(first.AsSpan(16), (ushort)(first.Length - 14));
        segments.Feed(first);
        var second = parts[..54].Concat(parts[79..]).ToArray();
        BinaryPrimitives.WriteUInt16BigEndian(second.AsSpan(16), (ushort)(second.Length - 14));
        BinaryPrimitives.WriteUInt32BigEndian(second.AsSpan(38), 35);
        segments.Feed(second);
        if (segments.Read().Units.Length != 4) throw new Exception("Segmented sync");
        TestSessionData();
        TestReverseSteps();
        TestReverseCycle();
        TestIncomeHands();
        TestDirectAndMimic();
        TestPurchaseRecovery();
        TestSwireCoins();
        TestGreyy();
        TestTerminal();
        var state = new RosterState();
        var sync = Sync(4);
        state.Accept(true, 306, sync);
        var expected = state.Read();
        if (expected.Shop is not { Gold: 1, Level: 3, FreeRefreshes: null }) throw new Exception("Economy");
        var shelf = sync[..12].Concat(Convert.FromHexString("020103008A000004013801")).Concat(sync[13..]).ToArray();
        state.Accept(true,306,shelf);
        if (state.Read().Shop?.Offers is not [{ Slot:1, Item:true, Price:4, Locked:true }, { Slot:2, Name:"空弦" }] ||
            !expected.Matches(state.Read()) || expected.SameAdvice(state.Read())) throw new Exception("Shop snapshot");
        var reward = sync[..12].Concat(Convert.FromHexString("030200008A000000008A000100008A00")).Concat(sync[13..]).ToArray();
        state.Accept(true,306,reward);
        if (state.Read().Shop is not { Offers: [], Rewards: [{ Slot:1 }, { Slot:2 }, { Slot:3 }] })
            throw new Exception("Free selection snapshot");
        using var store = new RosterMonitor();
        int changes = 0;
        store.ShopChanged += () => changes++;
        uint offset = 10;
        foreach (var payload in new[] {sync, shelf, shelf})
        {
            store.Feed(Packet(payload,306,offset));
            offset += (uint)payload.Length + 8;
        }
        if (changes != 2) throw new Exception("Duplicate shelf event");
        var prep = store.PreparationSnapshot() ?? throw new Exception("Missing preparation snapshot");
        if (prep.Shop.Gold != 1 || prep.Shop.Level != 3 || prep.Shop.FreeRefreshes != null ||
            prep.Roster.Round != prep.Progress.Round || prep.Progress.Phase != MatchPhase.Prep)
            throw new Exception("Inconsistent preparation snapshot");
        var sparse = sync[..12].Concat(Convert.FromHexString("020403008A000004013801")).Concat(sync[13..]).ToArray();
        store.Feed(Packet(sparse,306,offset));
        if (store.HighlightOffers is not [{ Slot:1 }, { Slot:5, Name:"空弦" }]) throw new Exception("Sparse slots");
        if (store.PreparationSnapshot()?.Shop.Offers is not [{ Slot:1 }, { Slot:5 }] ||
            prep.Shop.Offers[1].Slot != 2) throw new Exception("Preparation slot identity");
        store.Feed(Packet([1,4,4,0,0,0,0,0,0,0,0],302,offset + (uint)sparse.Length + 8));
        if (store.HighlightOffers is not [] || changes != 4) throw new Exception("Battle did not hide highlights");
        if (store.PreparationSnapshot() != null) throw new Exception("Battle exposed a stale shop");
        store.Stop();
        if (store.PreparationSnapshot() != null) throw new Exception("Stopped monitor exposed a shop");
        if (store.HighlightOffers != null || changes != 5) throw new Exception("CV fallback not restored");
        if (expected.Units.Length != 4) throw new Exception("Device or loose item included");
        var phase = new byte[16 + sync.Length];
        phase[0] = 1; phase[1] = 3; phase[2] = 4;
        sync.CopyTo(phase,16);
        state.Accept(true, 302, phase);
        if (!state.Read().Matches(expected)) throw new Exception("Round sync");
        byte[] withEnemies = [..phase[..12], ..waveHeader[..^2], 4, 0, ..phase[12..]];
        state.Accept(true, 302, withEnemies);
        if (state.Read().Wave is not [{ Count: 3, Index: 0 }]) throw new Exception("Missing prep enemies");
        state.Accept(true, 306, sync);
        if (state.Read().Wave is not [{ Count: 3 }]) throw new Exception("Shop update lost enemies");
        state.Accept(true, 306, Sync(5));
        if (state.Read().Wave is not []) throw new Exception("Leaked previous wave");
        state.Accept(true, 302, phase);
        var reconnect = Convert.FromHexString("00066D6F64655F310011616374336175746F63686573735F6D30310000000000000000000001000541536869700001000541536869700000");
        using var resumed = new RosterMonitor();
        resumed.Feed(Packet(reconnect.Concat(phase).ToArray(),300));
        if (resumed.Progress.MapId != "act3autochess_m01") throw new Exception("Map header");
        if (!resumed.Read().Matches(expected with { Session = resumed.Read().Session })) throw new Exception("Reconnect");
        state.Accept(false, 355, [2]);
        state.Accept(true, 306, sync);
        try { state.Read(); throw new Exception("Spectating accepted"); } catch (InvalidDataException) { }
        state.Reset("test");
        state.Accept(true, 354, new byte[7].Concat(sync).ToArray());
        if (!state.Read().Matches(expected with { Session = state.Read().Session })) throw new Exception("Purchase");
        expected = state.Read();
        state.Accept(false, 303, [1,2,3]);
        if (!state.Read().Matches(expected)) throw new Exception("Future data changed roster");
        state.Reset("test");
        state.Accept(false, 327, Convert.FromHexString("000002000000190004000601000000001A000500070200"));
        if (state.Read().Units.Any(u => u.Elite != null)) throw new Exception("Inferred identity");
        for (int i = 0; i < sync.Length; i++) state.Accept(true, 306, sync.AsSpan(0,i));

        var map = sim.Catalog!.Maps.First(m => m.Id == "act3autochess_m11");
        sim.ApplyOpening(new HashSet<string>(),map.Id);
        if (sim.Board.Id != map.Id || sim.SessionMap != map) throw new Exception("Opening map sync");
        var cells = map.Tiles.Select((t,i)=>(t,i)).Where(p=>p.t.Deployable && !p.t.High).Take(2).ToArray();
        var roster = new CurrentRoster(0,13, [
            ..cells.Select(c=>new CurrentPiece(c.i/map.Columns,c.i%map.Columns,"摆渡人",false,"right",[])),
            new CurrentPiece(-1,7,"慕斯",true,"",[])]);
        var plan = SceneView.PlanAsync(sim.Catalog,map,roster,new(),CancellationToken.None);
        until(() => plan.IsCompleted);
        var planned = plan.GetAwaiter().GetResult();
        if (planned.Score == null || planned.Units.Count(u => u.Name=="摆渡人") != 2 ||
            !planned.Units.Any(u=>u.Row >= 0 && u.Name == "慕斯" && u.Elite==true)) throw new Exception("Plan copies");
        var liveWave = roster with { Round = 5, Wave = RosterState.ReadPreview(waveHeader, 5) };
        if (liveWave.Matches(liveWave with { Wave = [] })) throw new Exception("Stale enemy preview");
        var check = SceneView.PlanAsync(sim.Catalog,map,liveWave,new(),CancellationToken.None);
        until(() => check.IsCompleted);
        if (!check.GetAwaiter().GetResult().Summary.Contains("地面 3 / 飞行 0"))
            throw new Exception("Wave not received by solver");
        var nativeRoster=liveWave with {Units=liveWave.Units.Where(u=>u.Row>=0).ToArray()};
        var coachPlan=SceneView.PlanAsync(sim.Catalog,map,nativeRoster,new(),CancellationToken.None,coachBonds:[]);
        until(()=>coachPlan.IsCompleted);
        var coach=coachPlan.GetAwaiter().GetResult();
        if(coach.Units.Length!=2 || coach.Steps.Length!=coach.Frames?.Length ||
            !(coach.Title=="AlphaArk 原生站位" || coach.Summary.Contains("本地站位回退")))
            throw new Exception("Coach placement bridge");
        Console.WriteLine(coach.Title+" "+coach.Summary);
        sim.ApplyOpening(new HashSet<string>(),null);
        var window = new MainWindow(sim, false);
        window.Show();
        window.FindControl<TabControl>("WorkspaceTabs")!.SelectedItem = window.FindControl<TabItem>("ToolsTab");
        Dispatcher.UIThread.RunJobs();
        if (window.FindControl<Panel>("ReverseChecks")!.Children.OfType<CheckBox>().Count(b => b.IsChecked == true) != 10 ||
            new[] { "CatchGreyy", "CatchMimic", "CatchTerminal" }.Any(n => window.FindControl<CheckBox>(n)!.IsChecked == true))
            throw new Exception("Reverse defaults");
        foreach (var name in new[] { "ReverseLoop", "ReverseAuto" })
            if (window.FindControl<Button>(name) is not { IsEffectivelyVisible:true, Tag: string, Bounds.Width: > 200 })
                throw new Exception("Missing step " + name);
        var toggle = window.FindControl<CheckBox>("EnableAfa")!;
        var keyBox = window.FindControl<TextBox>("AfaKey")!;
        if (toggle.IsChecked != false || keyBox.IsEnabled || !string.IsNullOrEmpty(keyBox.Text))
            throw new Exception("AFA must default off and empty");
        toggle.IsChecked = true;
        if (!keyBox.IsEnabled) throw new Exception("AFA input locked");
        keyBox.Text = "F2";
        toggle.IsChecked = false;
        if (keyBox.IsEnabled || window.FindControl<TextBlock>("SaleStatus")!.Text != "拖动出售 / 销毁")
            throw new Exception("Disabled AFA retained key");
        var speed = window.FindControl<Slider>("CycleSpeed")!;
        var coin = window.FindControl<Slider>("CoinSpeed")!;
        var intervals = window.FindControl<TextBlock>("CycleIntervals")!;
        if (window.FindControl<ComboBox>("ReverseMode")!.SelectedIndex != 0 || coin.Value != 3 || speed.Value != 1.5 || !speed.IsEffectivelyVisible ||
            intervals.Text != "刷新 233 · 动作 280 ms") throw new Exception("Default cycle speed");
        speed.Value = speed.Maximum;
        if (intervals.Text != "刷新 17 · 动作 17 ms" || window.FindControl<ComboBox>("ReverseMethod")!.SelectedIndex != 1)
            throw new Exception("Fastest cycle or default mouse method");
        speed.Value = 3;
        if (intervals.Text != "刷新 117 · 动作 140 ms") throw new Exception("Fast cycle speed");
        speed.Value = 1;
        if (intervals.Text != "刷新 350 · 动作 420 ms" || coin.Value != 3) throw new Exception("Original cycle speed");
        speed.Value = 1.5;
        using (var preview = window.CaptureRenderedFrame()) preview!.Save("debug/reverse-preview.png");
        window.FindControl<TabControl>("WorkspaceTabs")!.SelectedIndex = 1;
        void Step(string name) => window.FindControl<Button>(name)!.RaiseEvent(new RoutedEventArgs(Button.ClickEvent));
        if (window.FindControl<Button>("PreviousPhase") != null || window.FindControl<Button>("NextPhase") != null)
            throw new Exception("Test phase controls must be hidden in the session dashboard");
        var opening = window.FindControl<OpeningView>("OpeningPage")!;
        var ready = opening.InitializeCatalogAsync(sim.Catalog!, sim, window.FindControl<SettingsView>("SettingsPage")!);
        until(() => ready.IsCompleted);
        ready.GetAwaiter().GetResult();
        if (opening.Training.Count == 0) throw new Exception("Training options are missing");
        opening.Training[0].Checked = true;
        if (opening.TrainingSummary != "已选 1 项") throw new Exception("Training count did not update");
        var library = window.FindControl<RecommendationTemplate>("RecommendationPage")!;
        library.AttachCatalog(sim.Catalog!, sim);
        var cards = library.PrepareCards([new("sample", "空弦与佩佩", "", "local", "", "", "", "", "", 0, 0,
            ["精准"], [], ["空弦","佩佩","华法琳"], "", "", "", [], [])]);
        typeof(OpeningView).GetProperty(nameof(OpeningView.Recommendations))!.SetValue(opening, cards);
        Dispatcher.UIThread.RunJobs();
        using (var shot = window.CaptureRenderedFrame()) shot!.Save("debug/opening-cards.png");
        Dispatcher.UIThread.RunJobs();
        var scene = window.FindControl<SceneView>("ScenePage")!;
        var recommendations = window.FindControl<Expander>("SessionRecommendations")!;
        var dashboard = window.FindControl<Grid>("SessionDashboard")!;
        var scenePosition = scene.TranslatePoint(default, dashboard);
        var openingPosition = opening.TranslatePoint(default, dashboard);
        var recommendationPosition = recommendations.TranslatePoint(default, dashboard);
        if (!opening.IsEffectivelyVisible || !scene.IsEffectivelyVisible || !recommendations.IsEffectivelyVisible ||
            scenePosition == null || openingPosition == null || recommendationPosition == null ||
            scenePosition.Value.X <= openingPosition.Value.X || recommendationPosition.Value.X != scenePosition.Value.X ||
            recommendationPosition.Value.Y < scenePosition.Value.Y + scene.Bounds.Height)
            throw new Exception("Session dashboard must show opening, scene and recommendations together");
        var cardView = recommendations.GetVisualDescendants().OfType<RecommendationCardView>().Single();
        if (!cardView.GetVisualDescendants().OfType<Image>().Any(i => i.Source != null))
            throw new Exception("Opening recommendation portraits missing");
        recommendations.IsExpanded = false;
        Dispatcher.UIThread.RunJobs();
        recommendations.IsExpanded = true;
        scene.Attach(sim, window.FindControl<SettingsView>("SettingsPage")!);
        Dispatcher.UIThread.RunJobs();
        if (Environment.GetEnvironmentVariable("SA_TEST_LIVE_RECORDS") is { } records)
        {
            foreach (var file in records.Split(';')) Replay(file, scene, window);
            scene.Monitor.Stop();
            scene.RefreshRoster();
        }
        uint seq = 10;
        void Feed(int round)
        {
            var table = new List<byte> { 0,26 };
            for (byte id = 1; id <= 26; id++)
                table.AddRange(id <= 3 ? new byte[] {1,0,42,0,0,id,3} : new byte[] {0,0,0,0,0,id,0});
            var packet = Packet([..Sync(round),..table],306,seq);
            scene.Monitor.Feed(packet);
            scene.Monitor.Feed(packet); // TCP duplicate
            seq += (uint)packet.Length - 54;
        }
        var layout = Packet(Convert.FromHexString("000002000000190004000701000000001A000500080200"),327);
        BinaryPrimitives.WriteUInt16BigEndian(layout.AsSpan(34),51843);
        BinaryPrimitives.WriteUInt16BigEndian(layout.AsSpan(36),6101);
        scene.Monitor.Feed(layout);
        scene.RefreshRoster();
        Dispatcher.UIThread.RunJobs();
        using (var preview = window.CaptureRenderedFrame()) preview!.Save("debug/current-layout.png");
        var grid = scene.GetVisualDescendants().OfType<Avalonia.Controls.Primitives.UniformGrid>().Single(g => g.Name == "RosterBoard");
        if (grid.Children.Count != 36 || !grid.Children[6].GetVisualDescendants().OfType<TextBlock>().Any(t => t.Text == "↓") ||
            !grid.Children[14].GetVisualDescendants().OfType<TextBlock>().Any(t => t.Text == "→")) throw new Exception("Unknown cells");
        if (scene.GetVisualDescendants().OfType<ComboBox>().Any(c => c.Name != "LivePriority") ||
            !scene.FindControl<Expander>("StackStatistics")!.IsExpanded)
            throw new Exception("Live roster must show stack statistics instead of identity editors");
        Feed(4);
        scene.RefreshRoster();
        Dispatcher.UIThread.RunJobs();
        var logs = window.FindControl<ItemsControl>("LogEntries")!;
        var details = window.FindControl<Avalonia.Controls.Primitives.ToggleButton>("LogDetails")!;
        bool HasPacketLog() => logs.Items.OfType<RuntimeLogEntry>().Any(row => row.Heading.Contains("开局解析"));
        if (HasPacketLog()) throw new Exception("Packet log appeared in the primary panel");
        details.IsChecked = true;
        if (!HasPacketLog()) throw new Exception("Packet log was not preserved in details");
        details.IsChecked = false;
        var labels = scene.GetVisualDescendants().OfType<TextBlock>().Select(t => t.Text).ToArray();
        if (!labels.Any(t => t?.Contains("3人 已激活") == true)) throw new Exception("Bond display");
        if (!labels.Any(t => t?.StartsWith("未穿戴 1 件") == true) ||
            !labels.Any(t => t?.StartsWith("已穿戴 1 件") == true)) throw new Exception("Equipment panel");
        var stats = scene.FindControl<Expander>("StackStatistics")!;
        var size = stats.Bounds.Size;
        double RenderedWidth(string name)
        {
            var control = scene.GetVisualDescendants().OfType<Control>().Single(v => v.Name == name);
            return control.TranslatePoint(new Point(control.Bounds.Width,0),scene)!.Value.X -
                   control.TranslatePoint(default,scene)!.Value.X;
        }
        var expandedBoard = RenderedWidth("RosterBoard");
        var expandedBench = RenderedWidth("RosterBench");
        var expandedScene = scene.Bounds.Size;
        var rows = scene.FindControl<StackPanel>("BondRows")!;
        var sample = new BoardEvaluation([], new() { ["维多利亚"] = 287, ["奥术"] = 12 }, []);
        LiveBond[] bonds = [new("维多利亚", 1234, 3, true)];
        SceneView.RenderBondRows(rows, bonds, sample, true);
        Dispatcher.UIThread.RunJobs();
        using (var preview = window.CaptureRenderedFrame()) preview!.Save("debug/stack-gains.png");
        string?[] Values() => rows.GetVisualDescendants().OfType<TextBlock>().Select(t => t.Text).ToArray();
        if (!Values().Contains("1234（+287）") || !Values().Contains("—（+12）") ||
            Values().Count(t => t == "维多利亚") != 1) throw new Exception("Recommendation gain");
        SceneView.RenderBondRows(rows, scene.Monitor.Progress.Bonds, sample, false);
        Dispatcher.UIThread.RunJobs();
        if (!Values().Contains("42") || Values().Any(t => t?.Contains("（+") == true))
            throw new Exception("Recommendation leaked into live values");
        recommendations.IsExpanded = false;
        Dispatcher.UIThread.RunJobs();
        using (var snapshot = window.CaptureRenderedFrame()) snapshot!.Save("debug/stack-panel.png");
        if (expandedScene != scene.Bounds.Size || expandedBoard < 440 ||
            Math.Abs(RenderedWidth("RosterBoard") - expandedBoard) > 1 ||
            Math.Abs(RenderedWidth("RosterBench") - expandedBench) > 1)
            throw new Exception($"Recommendation toggle resized board or bench: {expandedBoard} -> {RenderedWidth("RosterBoard")}");
        if (size != stats.Bounds.Size || size.Width == 0) throw new Exception("Stack panel resized");
        recommendations.IsExpanded = true;
        stats.IsExpanded = false;
        Dispatcher.UIThread.RunJobs();
        if (stats.Bounds.Height >= size.Height) throw new Exception("Stack panel did not collapse");
        stats.IsExpanded = true;
        Step("RefreshAdvisorButton");
        var advisor = window.FindControl<SelectableTextBlock>("AdvisorAnswer")!;
        until(() => advisor.Text?.Contains("金币 1 · 商店 3 级 · 免费刷新 待确认") == true);
        sim.SyncMap(map.Id);
        scene.MapChanged();
        until(() => scene.GetVisualDescendants().OfType<TextBlock>()
            .Any(t => t.Text == "当前站位 · 实况层数"));
        sim.ApplyOpening(new HashSet<string>(),null);
        scene.MapChanged();
        Dispatcher.UIThread.RunJobs();
        using var frame = window.CaptureRenderedFrame();
        frame!.Save("debug/current-roster.png");
        Feed(5);
        scene.RefreshRoster();
        Dispatcher.UIThread.RunJobs();
        var view = scene.FindControl<ContentControl>("Results")!.Content;
        Feed(5);
        scene.RefreshRoster();
        if (!ReferenceEquals(view, scene.FindControl<ContentControl>("Results")!.Content))
            throw new Exception("Duplicate sync rebuilt editor");
        var priority = scene.GetVisualDescendants().OfType<ComboBox>().Single(c => c.Name == "LivePriority");
        if (priority.ItemCount != 4) throw new Exception("Missing preferences");
        priority.SelectedIndex = 2;
        if (scene.GetVisualDescendants().OfType<Button>().Any(b => b.Content is "复制纯文本" or "导入无限制站位"))
            throw new Exception("Obsolete live controls");
        var tracker = new SessionTracker();
        if (tracker.Observe(null, 0) != SessionAction.Follow ||
            tracker.Observe(MatchPhase.Prep, 5) != SessionAction.Follow ||
            tracker.Observe(null, 5) != SessionAction.Hold ||
            tracker.Observe(null, 0) != SessionAction.Hold ||
            tracker.Observe(MatchPhase.Battle, 5) != SessionAction.Follow ||
            tracker.Observe(null, 0) != SessionAction.Hold ||
            tracker.Observe(MatchPhase.Prep, 6) != SessionAction.Follow ||
            tracker.Observe(MatchPhase.Result, 15) != SessionAction.Follow ||
            tracker.Observe(null, 0) != SessionAction.Hold ||
            tracker.Observe(MatchPhase.Prep, 1) != SessionAction.NewMatch ||
            tracker.Observe(MatchPhase.Prep, 1) != SessionAction.Follow)
            throw new Exception("Session incorrectly restarted opening capture");
        Step("RefreshAdvisorButton");
        until(() => advisor.Text?.Contains("金币 1 · 商店 3 级 · 免费刷新 待确认") == true);
        Step("ExitAdvisorButton");
        if (!string.IsNullOrEmpty(advisor.Text) || scene.Monitor.Snapshot().Roster == null)
            throw new Exception("Advisor exit interfered with live roster");
        Step("RefreshAdvisorButton");
        until(() => advisor.Text?.Contains("金币 1 · 商店 3 级 · 免费刷新 待确认") == true);
        var advice = advisor.Text;
        var battle = Packet([1,4,5,0,0,0,0,0,0,0,0], 302, seq);
        scene.Monitor.Feed(battle);
        scene.RefreshRoster();
        if (!ReferenceEquals(view, scene.FindControl<ContentControl>("Results")!.Content))
            throw new Exception("Battle discarded the displayed roster");
        scene.Monitor.Stop();
        scene.RefreshRoster();
        if (!ReferenceEquals(view, scene.FindControl<ContentControl>("Results")!.Content) || advisor.Text != advice)
            throw new Exception("Connection loss discarded the displayed roster or advice");
        if (!scene.AdviceStale) throw new Exception("Expired advice presented as live");
        if (scene.Monitor.Snapshot().Roster != null) throw new Exception("Expired roster available as live");
        scene.ClearLiveView();
        if (scene.FindControl<ContentControl>("Results")!.Content != null) throw new Exception("Explicit clear failed");
        var clock = (DispatcherTimer)typeof(MainWindow)
            .GetField("companionTimer", System.Reflection.BindingFlags.Instance | System.Reflection.BindingFlags.NonPublic)!
            .GetValue(window)!;
        clock.Start();
        Step("CompanionButton");
        if (clock.IsEnabled || scene.Listening || opening.Recommendations.Length != 0 ||
            window.FindControl<TextBlock>("PhaseLabel")!.Text != "等待开局")
            throw new Exception("Stop did not reset the session and return to opening");
        window.Close();
        Console.WriteLine("PASS local roster decoder, layout, privacy, UI, gear, direction, bench, overwrite protection");
    }
}
