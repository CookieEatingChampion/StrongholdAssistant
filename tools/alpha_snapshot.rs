//! Offline snapshot -> AlphaArk econ attention logits, using upstream feature encoding.
use serde_json::{json,Value};
use stronghold_rs::{env::Shared,game::*,econ::{attn,cands::EnumExtra,encode::St}};
use std::io::Read;

fn main() {
    std::thread::Builder::new().stack_size(32<<20).spawn(run).unwrap().join().unwrap();
}
fn run() {
    let mut raw = String::new();
    std::io::stdin().read_to_string(&mut raw).unwrap();
    let x:Value = serde_json::from_str(&raw).unwrap();
    let sh = Shared::load(Some(&std::env::args().nth(1).unwrap()));
    let d = &sh.d;
    let mut g = Game::new(d,1);
    g.stage_id = x["stage"].as_str().map(String::from);
    g.boss_id = x["boss"].as_str().map(String::from);
    g.setup.stage_id=g.stage_id.clone();
    g.setup.boss_id=g.boss_id.clone();
    g.setup.hidden_boss_id=None;
    g.round = x["turn"].as_i64().unwrap();
    g.phase = Phase::Prep;
    g.lp = x["life"].as_f64().unwrap_or(18.);
    g.funds = x["gold"].as_f64().unwrap();
    g.shop.level = x["level"].as_i64().unwrap();
    g.shop.upgrade_price = x["upgrade"].as_f64().unwrap_or(999.);
    g.shop.free_refreshes = x["free"].as_i64().unwrap_or(0);
    g.disabled_bonds = x["disabled"].as_array().unwrap().iter().filter_map(|v| d.bid(v.as_str()?)).collect();
    g.banned_chess = x["excluded"].as_array().unwrap().iter().filter_map(|v| d.cid(v.as_str()?)).collect();
    g.pool = stronghold_rs::pool::SharedPool::new(d,&g.banned_chess);
    g.bond_choice = None;
    for (name,n) in x["layers"].as_object().unwrap() {
        if let Some(b)=d.bid(name) { g.layers.push((b,n.as_f64().unwrap())); }
    }
    let coach=x["coach"]==true;
    let mut units=Vec::new();
    let mut items=Vec::new();
    let mut fielded=Vec::new();
    let mut benched=Vec::new();
    for u in x["units"].as_array().unwrap() {
        let mut p = g.new_piece(Kind::Chess,d.cid(u["id"].as_str().unwrap()).unwrap());
        units.push(p.uid);
        if u["justFielded"]==true { fielded.push(p.uid); }
        if u["justBenched"]==true { benched.push(p.uid); }
        for item in u["gear"].as_array().unwrap() {
            p.items.push(g.new_piece(Kind::Item,d.iid(item.as_str().unwrap()).unwrap()));
        }
        let r=u["row"].as_i64().unwrap() as i32;
        let c=u["col"].as_i64().unwrap() as i32;
        if r<0 { g.hand[c as usize]=Some(p); }
        else {
            p.dir=match u["direction"].as_str() {
                Some("up")=>Some(Dir::Up),Some("down")=>Some(Dir::Down),
                Some("left")=>Some(Dir::Left),_=>Some(Dir::Right)
            };
            g.board.set((FIELD_R1-r,FIELD_C0+c),p);
        }
    }
    for (i,v) in x["loose"].as_array().unwrap().iter().enumerate() {
        let p=g.new_piece(Kind::Item,d.iid(v.as_str().unwrap()).unwrap());
        items.push(p.uid);
        let slot=x["slots"][i].as_u64().map(|v|v as usize).unwrap_or(i);
        assert!(slot<32);
        if slot>=g.temp.len() {g.temp.resize(slot+1,None);}
        assert!(g.temp[slot].is_none());
        g.temp[slot]=Some(p);
    }
    g.bonds=stronghold_rs::bonds::compute_bonds(d,&g.board,&g.hand,&g.layers,&[]);
    for s in x["offers"].as_array().unwrap() {
        let name=s["id"].as_str().unwrap();
        let (kind,id)=if s["item"]==true {(Kind::Item,d.iid(name).unwrap())} else {(Kind::Chess,d.cid(name).unwrap())};
        g.shop.slots.push(Some(Slot{kind,id,base_price:s["price"].as_f64().unwrap(),frozen:s["locked"]==true,sold:false}));
    }
    g.shop.frozen=g.shop.slots.iter().flatten().any(|s|s.frozen);
    if coach && x["reward"]==true {
        let slots=g.shop.slots.drain(..).flatten().map(|s|OfferSlot{kind:s.kind,id:s.id,price:0.,sold:false}).collect();
        g.offers.push(Offer{tier:None,source:"live".into(),label:None,slots,picks:Some(1),taken:0,due:g.round});
    }
    let cards:Vec<Value>=x["bounties"].as_array().into_iter().flatten().enumerate().map(|(i,c)|{
        let mut card=stronghold_rs::choices::bounty_card(d,c);
        card["idx"]=json!(i);
        card
    }).collect();
    let phase=if !cards.is_empty() {
        g.phase=Phase::SpDraft;
        "card"
    } else if !g.offers.is_empty() && !g.offer_blocked() {"offer"} else {"econ"};
    let ctx=g.cctx(&sh.tabs);
    let mut cs=if phase=="card" {
        let available:Vec<_>=(0..cards.len()).collect();
        g.enumerate_cards(&sh.tabs,&cards,&available,&|game,k|game.bounty_kill_chance(k))
    } else if phase=="offer" {g.enumerate_offer(&sh.tabs,&ctx)} else {
        g.enumerate_econ(&sh.tabs,&sh.gains,&ctx,&EnumExtra{froze:x["froze"]==true,fielded:&fielded,benched:&benched,linked:&[]})
    };
    let total=cs.len();
    if !coach {cs.retain(|c|matches!(c.act.kind(),"buy"|"refresh"|"level"|"end"));}
    let count=|k:&str|x["history"][k].as_i64().unwrap_or(0);
    let st=St{refreshes:count("refreshes"),buys:count("buys"),sells:count("sells"),steps:count("steps")};
    let toks=g.tokens(&sh.tabs,&ctx,&st,phase,None,&cs);
    let (logits,_)=attn::forward_toks(sh.attn.as_ref().unwrap(),&mut Default::default(),&toks,&cs);
    let out:Vec<_>=cs.iter().zip(logits).filter_map(|(c,l)|{
        let mut action:Value=serde_json::from_str(&c.act.json()).unwrap();
        // Engine UIDs are local to this snapshot. Export indices into the input arrays.
        for (field,ids) in [("uid",&units),("item",&items),("target",&units),("source",&units)] {
            if let Some(uid)=action[field].as_u64() {
                action[field]=json!(ids.iter().position(|&id|u64::from(id)==uid)?);
            }
        }
        if matches!(c.act.kind(),"sell"|"equip"|"field"|"bench") {
            let mut test=g.clone();
            if !test.apply_cand(&c.act) {return None;}
            if c.act.kind()=="sell" {action["income"]=json!((test.funds-g.funds) as i64);}
            if c.act.kind()=="field" {
                let uid=units[action["uid"].as_u64()? as usize];
                let ((r,col),_)=test.board.v.iter().find(|(_,p)|p.uid==uid)?;
                action["row"]=json!(FIELD_R1-r);
                action["col"]=json!(col-FIELD_C0);
            }
        }
        Some(json!({"action":action,"logit":l}))
    }).collect();
    println!("{}",json!({"schema":2,"all":total,"actions":out}));
}
