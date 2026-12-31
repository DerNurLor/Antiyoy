"""Autonomous population invariants and optional real-game PPO smoke test."""
import argparse
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(HERE))
import autonomous_league as a
import neural_league as l
import training_profile as p
import training_storage as storage

SUITE="classic-v1-p8-r12"
def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def write(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(data))
def raw(w=4,land=.5,q=.4,actual=1,farms=.1,defense=.2):
    v=dict(matches=8,wins_by_territory=w,opponent_wins=8-w,ties=0,actual_wins=actual,actual_finishes=2,
        model_seats=8,baseline_seats=8,model_mean_territory=land,baseline_mean_territory=1-land,
        model_survivors=6,model_mean_quality=q,baseline_mean_quality=.4,model_mean_farm_density=farms,
        model_mean_fortified_border=defense,model_mean_economy=.4,model_mean_army_ready=.3,model_mean_profit=8)
    for k in ("quality","farm_density","fortified_border","economy","army_ready","profit"):
        v["model_survivor_mean_"+k]=v["model_mean_"+k]
    return v
def valid():
    profile=p.preset("autonomous")
    assert p.validate(profile)==profile and not any(profile["events"].values())
    for bad in (dict(profile,teacher_games=4),dict(profile,auto_experiments=True),
                dict(profile,reward=dict(profile["reward"],farms=1)),dict(profile,events=dict(profile["events"],recruit=.1))):
        try:p.validate(bad)
        except ValueError:pass
        else:raise AssertionError("Hand-shaped learning enabled")
    assert len(a.historical_slots(range(16),3))==8
    assert set(a.historical_slots(range(16),3).values())=={1,2,3}
    assert not any((k+k//4)%4<2 for k in a.historical_slots(range(16),3))
    r=raw();c=raw(6,.65,0,2,0,0)
    report=dict(benchmark_id=SUITE,fixed_candidate=c,fixed_reference=r,fixed_archive=[])
    passed,index,details=a.evaluate(report,None,SUITE,"a"*64,"b"*64,"run",True,False,[])
    assert passed and details["fixed_pass"] and "quality" not in details["fixed_gate"]
    assert a.strength(a.metrics(c,8))>a.strength(a.metrics(r,8))
    weaker=dict(report,fixed_candidate=raw(1,.2,1,0,.4,.7),fixed_reference=c)
    assert not a.evaluate(weaker,index,SUITE,"c"*64,"a"*64,"next",True,False,[])[0]
    spec=importlib.util.spec_from_file_location("trainer",HERE/"train-forever.py")
    t=importlib.util.module_from_spec(spec);spec.loader.exec_module(t)
    assert t.promotion(dict(head_to_head=c,heldout_trained=c,heldout_reference=r),True)[0]
    assert not t.promotion(dict(head_to_head=r,heldout_trained=c,heldout_reference=r),True)[0]
    print("AUTONOMOUS OUTCOME-ONLY REWARDS, SLOT SCHEDULE AND GATES PASS")
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp);(root/"champion.bin").write_bytes(b"champion");(root/"working-policy.bin").write_bytes(b"working")
        reference=a.metrics(r,8);v=a.metrics(c,8)
        d=None
        for i in range(8):
            effective,config=l.plan(root,SUITE,profile,index,digest,3,8)
            assert profile==effective and config["branch"]==a.BRANCHES[i%4]
            assert config["entropy"]==a.EXPLORATION[i%4] and config["mode"]=="autonomous"
            assert l.verified(root,config["seed"],digest)
            if i==0:assert config["seed"]["sha256"]==digest(root/"working-policy.bin")
            if i>=4:assert config["seed"]["path"].startswith("runs/")
            run=root/"runs"/str(i);run.mkdir(parents=True)
            selected=run/"neural-policy.bin";selected.write_bytes(str(i).encode())
            (run/"selected-optimizer.pt").write_bytes(b"adam")
            archive=root/"benchmarks"/SUITE/"models"/(digest(selected)+".bin")
            archive.parent.mkdir(parents=True,exist_ok=True);archive.write_bytes(selected.read_bytes())
            report=dict(league_matches=[dict(opponent=e["sha256"],wins=5,losses=2,ties=1) for e in config["pool"] if e["sha256"]!=digest(selected)],league_shortlist=[])
            meta=dict(league=config,benchmark_id=SUITE)
            d,res=l.finish(root,meta,report,dict(fixed_candidate=v,fixed_reference=reference),run,digest)
            write(l.path(root,SUITE),d)
            assert l.finish(root,meta,report,dict(fixed_candidate=v,fixed_reference=reference),run,digest)[0]==d
            assert d["cycles"]==0 and d["autonomous"]["cycles"]==i+1
            assert res["evolution"]["population"]==min(i+1,4)
        assert set(d["autonomous"]["branches"])==set(a.BRANCHES)
        assert len(d["autonomous"]["archive"])==1 # identical behavior: keep one niche
        original=copy.deepcopy(d)
        assert l.plan(root,SUITE,p.preset(),index,digest,3,8)[1]["branch"]=="overall"
        assert l.load(root,SUITE)==original
        branch=l.branch_state(d,dict(mode="autonomous",branch="auto-1"))
        assert branch is d["autonomous"]["branches"]["auto-1"]
        protected,hashes=storage.protected(root)
        assert all((root/b["head"]["path"]).resolve() in protected for b in d["autonomous"]["branches"].values())
        assert d["autonomous"]["archive"][0]["sha256"] in hashes
        assert (root/"champion.bin").read_bytes()==b"champion"
    old=dict(sha256="a",metrics=v);different=dict(sha256="b",metrics=dict(v,farms=.45,defense=.6))
    assert len(a.update_archive([old],different,reference))==2
    bad=dict(sha256="c",metrics=dict(v,wins=0,game=-.4,farms=.8))
    assert bad not in a.update_archive([old],bad,reference)
    print("AUTONOMOUS LINEAGES, ARCHIVE DIVERSITY, STORAGE AND MODE ISOLATION PASS")

def integration(root,seed):
    cmd=[sys.executable,str(HERE/"train-forever.py"),"--data-dir",str(root),"--cycles","2",
         "--seed-model",str(seed),"--profile","autonomous","--backend","cpu","--workers","2","--worker-heap","512m",
         "--minibatch","128","--epochs","1","--games","16","--rounds","12","--validation","8","--test","8",
         "--benchmark-games","8","--benchmark-rounds","12","--nice","0","--shortlist","2","--league-games","4"]
    subprocess.run(cmd,check=True,timeout=720)
    d=l.load(root,SUITE)
    assert d["cycles"]==0 and d["autonomous"]["cycles"]==2
    assert set(d["autonomous"]["branches"])=={"auto-1","auto-2"}
    for kind,b in d["autonomous"]["branches"].items():
        run=(root/b["head"]["path"]).parent
        r=json.loads((run/"neural-training-report.json").read_text())
        config=json.loads((run/"config.json").read_text())
        assert config["league"]["mode"]=="autonomous" and config["profile"]["teacher_games"]==0
        assert r["training_curriculum"]=={"autonomous_self":4,"autonomous_duel":12}
        assert r["training_opponents"]=={"-1":16}
        assert sum(r["league_rollout_opponents"].values())==8
        assert r["human_learning"]["status"]=="autonomous_disabled"
        assert r["search_learning"]["teacher_games"]==8 and r["search_learning"]["search_calls"]>0
        assert r["performance"]["search_teacher_games"]==8
        assert r["search_learning"]["search_errors"]==0
        assert r["invalid_actions"]==0 and r["ppo_samples"]>0
        assert r["training_matchups"]["missing"]==0
        assert r["training_matchups"]["curriculum"]["autonomous_self"]["contested_games"]==0
        assert r["training_matchups"]["curriculum"]["autonomous_duel"]["contested_games"]==12
        assert l.verified(root,b["head"],digest)
    assert json.loads((root/"state.json").read_text())["ppo_games"]==32
    print("REAL AUTONOMOUS PPO AND HISTORICAL OPPONENTS PASS")

if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--integration",type=Path)
    parser.add_argument("--seed",type=Path)
    args=parser.parse_args()
    valid()
    if args.integration:integration(args.integration,args.seed.resolve())
