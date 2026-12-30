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
    for u in x["units"].as_array().unwrap() {
        let mut p = g.new_piece(Kind::Chess,d.cid(u["id"].as_str().unwrap()).unwrap());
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
        if i<g.temp.len() {g.temp[i]=Some(p);} else {g.temp.push(Some(p));}
    }
    g.bonds=stronghold_rs::bonds::compute_bonds(d,&g.board,&g.hand,&g.layers,&[]);
    for s in x["offers"].as_array().unwrap() {
        let name=s["id"].as_str().unwrap();
        let (kind,id)=if s["item"]==true {(Kind::Item,d.iid(name).unwrap())} else {(Kind::Chess,d.cid(name).unwrap())};
        g.shop.slots.push(Some(Slot{kind,id,base_price:s["price"].as_f64().unwrap(),frozen:s["locked"]==true,sold:false}));
    }
    g.shop.frozen=g.shop.slots.iter().flatten().any(|s|s.frozen);
    let ctx=g.cctx(&sh.tabs);
    let mut cs=g.enumerate_econ(&sh.tabs,&sh.gains,&ctx,&EnumExtra{froze:false,fielded:&[],benched:&[],linked:&[]});
    let total=cs.len();
    cs.retain(|c|matches!(c.act.kind(),"buy"|"refresh"|"level"|"end"));
    let st=St{refreshes:0,buys:0,sells:0,steps:0};
    let toks=g.tokens(&sh.tabs,&ctx,&st,"econ",None,&cs);
    let (logits,_)=attn::forward_toks(sh.attn.as_ref().unwrap(),&mut Default::default(),&toks,&cs);
    let out:Vec<_>=cs.iter().zip(logits).map(|(c,l)|json!({"action":serde_json::from_str::<Value>(&c.act.json()).unwrap(),"logit":l})).collect();
    println!("{}",json!({"all":total,"actions":out}));
}
