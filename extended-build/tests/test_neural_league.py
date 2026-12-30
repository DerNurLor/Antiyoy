"""Deterministic league state tests; real matches are tested separately in CI."""
import copy
import hashlib
import json
import pathlib
import sys
import tempfile
import subprocess
import argparse
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
import neural_league as league
import training_profile as profiles
import benchmark

def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def write(p,d):
    p.parent.mkdir(parents=True,exist_ok=True)
    p.write_text(json.dumps(d))
def main():
    with tempfile.TemporaryDirectory() as tmp:
        root=pathlib.Path(tmp);suite="classic-v1-p8-r12"
        (root/"champion.bin").write_bytes(b"champion")
        (root/"working-policy.bin").write_bytes(b"working")
        base=profiles.preset();original=copy.deepcopy(base)
        v=dict(game=.4,quality=.2,survival=.4,farms=.05,defense=.10,economy=.2,army=.2)
        index=dict(id=suite,records={},high_water={k:v[k] for k in benchmark.TOLERANCE})
        assert league.adapt(base,"defense",dict(v,defense=0),index)[0]["reward"]["defense"]<=round(base["reward"]["defense"]*1.35,5)
        for i in range(8):
            p,c=league.plan(root,suite,base,index,digest,3,8)
            assert c["branch"]==league.BRANCHES[i%4] and p["opponents"]=="mixed" and base==original
            assert league.verified(root,c["seed"],digest)
            assert c["random_baseline"]==(i%4==0)
            if i>=4:assert c["seed"]["path"].startswith("runs/") and c["seed"]["optimizer"].endswith(".pt")
            run=root/"runs"/str(i);run.mkdir(parents=True)
            selected=run/"neural-policy.bin";selected.write_bytes(str(i).encode())
            (run/"selected-optimizer.pt").write_bytes(b"adam")
            report=dict(league_matches=[dict(opponent=e["sha256"],wins=5,losses=2,ties=1) for e in c["pool"]],league_shortlist=[])
            meta=dict(league=c,benchmark_id=suite)
            d,res=league.finish(root,meta,report,dict(fixed_candidate=v),run,digest)
            write(league.path(root,suite),d)
            assert d["cycles"]==i+1
            again,_=league.finish(root,meta,report,dict(fixed_candidate=v),run,digest)
            assert again==d
            assert d["ratings"][digest(selected)]["games"]==8*len(c["pool"])
            assert (root/"champion.bin").read_bytes()==b"champion"
        assert set(d["branches"])==set(league.BRANCHES)
        assert abs(sum(x["elo"]-1500 for x in d["ratings"].values()))<1e-8
        print("LEAGUE ISOLATION, ADAPTATION, REAL-RESULT ELO, IDEMPOTENCE PASS")
def transfers():
    with tempfile.TemporaryDirectory() as tmp:
        root=pathlib.Path(tmp);suite="classic-v1-p8-r12"
        champ=root/"champion.bin";champ.write_bytes(b"strong")
        old=root/"old.bin";old.write_bytes(b"weak")
        army=root/"war.bin";army.write_bytes(b"rush")
        weak=dict(game=.1,wins=.25,quality=.2,survival=.4,farms=.05,defense=.10,economy=.2,army=.2)
        strong=dict(weak,game=.6,wins=.625,survival=.45)
        war=dict(strong,army=.45,game=.56)
        head=league.entry(root,old,digest,weak)
        specialist=league.entry(root,army,digest,war)
        d=dict(id=suite,cycles=1,branches={"economy":{"head":head,"best":head},"war":{"head":specialist,"best":specialist}},ratings={},last_run=None)
        write(league.path(root,suite),d)
        index=dict(id=suite,records={"overall":{"sha256":digest(champ),"metrics":strong}},high_water={k:strong[k] for k in benchmark.TOLERANCE})
        (root/"torch-optimizer.pt").write_bytes(b"adam")
        write(root/"torch-optimizer.json",{"model_sha256":digest(champ)})
        profile=profiles.preset()
        profile["events"]["starvation"]=0
        p,c=league.plan(root,suite,profile,index,digest,3,8)
        assert c["seed"]["sha256"]==digest(champ) and c["seed"]["optimizer"]=="torch-optimizer.pt"
        assert c["transfer"]["from_sha256"]==digest(old)
        assert c["war_opponent"]==digest(army) and {e["sha256"] for e in c["pool"]}=={digest(old),digest(champ),digest(army)}
        assert p["events"]["starvation"]==0 and p["events"]["recruit"]<profile["events"]["recruit"]
        d["branches"]["economy"]["last_transfer_sha256"]=digest(champ)
        write(league.path(root,suite),d)
        _,again=league.plan(root,suite,profile,index,digest,3,8)
        assert again["transfer"] is None and again["seed"]==head
        assert league.transfer_seed({},dict(head,metrics=None),c["seed"]) is None
        write(root/"torch-optimizer.json",{"model_sha256":digest(old)})
        assert "optimizer" not in league.champion_seed(root,index["records"],d["branches"],digest)
        print("VERIFIED DONOR TRANSFER, SPECIALIST CURRICULUM AND DISABLED REWARDS PASS")

def integration(root,seed):
    here=pathlib.Path(__file__).resolve().parents[1]
    cmd=[sys.executable,str(here/"train-forever.py"),"--data-dir",str(root),"--cycles","2",
         "--seed-model",str(seed),"--backend","cpu","--workers","2","--worker-heap","512m",
         "--minibatch","128","--epochs","1","--games","16","--teacher-games","0","--rounds","12",
         "--validation","8","--test","8","--benchmark-games","8","--benchmark-rounds","12","--nice","0",
         "--league","--shortlist","2","--league-games","4"]
    subprocess.run(cmd,check=True,timeout=420)
    d=league.load(root,"classic-v1-p8-r12")
    assert d["cycles"]==2 and set(d["branches"])=={"overall","economy"}
    for kind,b in d["branches"].items():
        e=b["head"];run=(root/e["path"]).parent
        r=json.loads((run/"neural-training-report.json").read_text())
        config=json.loads((run/"config.json").read_text())
        assert len(r["league_shortlist"])==2 and sum(x["selected"] for x in r["league_shortlist"])==1
        assert r["league_matches"] and sum(x["wins"]+x["losses"]+x["ties"] for x in r["league_matches"])==4*len(r["league_matches"])
        assert r["league_rollout_opponents"] and sum(r["league_rollout_opponents"].values())>0
        assert r["invalid_actions"]==0 and config["league"]["branch"]==kind
        assert r["training_curriculum"]=={"standard":11,"opening_rush":2,"fortified_rush":1,"neural_pressure":2}
        m=r["training_matchups"]
        assert m["games"]==16 and m["missing"]==0 and sum(x["games"] for x in m["scenarios"].values())==16
        assert {k:v["games"] for k,v in m["curriculum"].items()}==r["training_curriculum"]
        assert m["curriculum"]["fortified_rush"]["rush_seats"]>0
        for x in m["curriculum"].values():
            assert 0<=x["actual_wins"]<=x["actual_finishes"]<=x["contested_games"]<=x["games"]
            assert 0<=x["survivors"]<=x["learner_seats"]

        assert r["evaluation_plan"]["random_baseline_evaluated"]==(kind=="overall")
        assert (r["heldout_random"] is not None)==(kind=="overall")
        for x in r["league_shortlist"]:
            assert (root/"benchmarks"/d["id"]/"models"/(x["sha256"]+".bin")).is_file()
        assert not list((run/"checkpoints").glob("at-*")), "Unneeded validation files retained"
        assert (root/e["optimizer"]).is_file() and league.verified(root,e,digest)
    assert d["ratings"] and all(r["games"]==r["wins"]+r["losses"]+r["ties"] for r in d["ratings"].values())
    state=json.loads((root/"state.json").read_text())
    assert state["ppo_games"]==32
    print("REAL PARALLEL LEAGUE, SHORTLIST AND ARCHIVED OPPONENTS PASS",flush=True)

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--integration",type=pathlib.Path)
    parser.add_argument("--seed",type=pathlib.Path)
    args=parser.parse_args()
    main();transfers()
    if args.integration:integration(args.integration,args.seed.resolve())
