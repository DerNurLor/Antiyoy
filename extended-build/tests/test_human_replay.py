"""Contract tests for truthful, outcome-qualified replay and conservative update."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import tempfile
import sys
import numpy as np
from types import SimpleNamespace
HERE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(HERE))
import human_replay as h

def create(root,name,outcome="won",bad=False,deep=False,*,seed=12,size=2,bots=1,stamp=1000,tag=None,source="browser"):
    p=root/"play-sessions"/name;p.mkdir(parents=True)
    model=(b"AYN5" if deep else b"AYN4")+b"fixture"
    (p/"model.bin").write_bytes(model)
    m=dict(schema=1,outcome=outcome,winner=0 if outcome=="won" else 1,compatible=True,eligible=True,
           invalid="",skipped=0,actions=64,turns=6,family_rows=32,spatial_rows=32,timestamp_ms=stamp,
           model_sha256=hashlib.sha256(model).hexdigest(),size=size,bots=bots,seed=seed,source=source)
    for k,w in enumerate(h.WIDTHS):
        a=np.zeros((32,w),dtype="<f4")
        a[:,0]=1;a[:,h.INPUTS]=7;a[:,h.INPUTS+1]=1
        if k:a[:,h.INPUTS+2+60]=1
        if tag is not None:a[:,1]=np.arange(len(a));a[:,2]=tag
        if bad:a[:,h.INPUTS+1]=5  # outside the allowed mask
        a.tofile(p/h.NAMES[k])
    (p/"human-result.json").write_text(json.dumps(m))
    return p,m

def sampling():
    with tempfile.TemporaryDirectory() as t:
        root=Path(t)
        good,m=create(root,"1"*20)
        create(root,"2"*20,"lost");create(root,"3"*20,"abandoned");create(root,"4"*20,bad=True)
        other,_=create(root,"5"*20,deep=True)
        truncate,_=create(root,"6"*20);(truncate/h.NAMES[1]).write_bytes(b"partial")
        mismatch,_=create(root,"7"*20);(mismatch/"model.bin").write_bytes(b"AYN4changed")
        (root/"play-sessions"/("8"*20)).symlink_to(good,target_is_directory=True)
        tr,te,games=h.load_samples(root,False,np.random.default_rng(42))
        assert games==["1"*20],games
        assert all(len(a)==24 for a in tr) and all(len(a)==8 for a in te)
        assert h.summary(root)["wins"]==5
        assert h.load_samples(root,True,np.random.default_rng(42))[2]==["5"*20]
        for kind,w in enumerate(h.WIDTHS):
            a=np.zeros((2,w),np.float32);a[:,h.INPUTS]=7;a[:,h.INPUTS+1]=1
            assert h.valid_rows(a,kind)
            a[0,h.INPUTS+1]=1.5;assert not h.valid_rows(a,kind)
            a[0,h.INPUTS+1]=1;a[0,0]=np.nan;assert not h.valid_rows(a,kind)
    print("HUMAN REPLAY: outcome, mask, format, integrity and partial game exclusions PASS")

def undo_journal_archive():
    with tempfile.TemporaryDirectory() as t:
        root=Path(t)
        clean,old=create(root,"1"*20,source="browser")
        invalid,d=create(root,"2"*20,source="browser")
        d.update(invalid="undo",eligible=False)
        (invalid/"human-result.json").write_text(json.dumps(d))
        android,d=create(root,"3"*20,source="android")
        d.update(invalid="undo",eligible=False)
        (android/"human-result.json").write_text(json.dumps(d))
        fixed,d=create(root,"4"*20,source="android")
        d.update(recording_revision=2,undo_count=3,discarded_actions=18)
        (fixed/"human-result.json").write_text(json.dumps(d))
        extra,d=create(root,"5"*20)
        d.update(recording_revision=2,undo_count=1,discarded_actions=1)
        (extra/"human-result.json").write_text(json.dumps(d))
        # A manifest cannot hide leftover data from an abandoned branch.
        with (extra/h.NAMES[1]).open("ab") as f:f.write(bytes(h.WIDTHS[1]*4))
        malformed,d=create(root,"6"*20)
        d.update(recording_revision=2,undo_count=0,discarded_actions=10)
        (malformed/"human-result.json").write_text(json.dumps(d))
        assert not h.qualified(d)
        rows=h.manifests(root)
        assert [p.name for p,d in rows if h.qualified(d) and h.verified(p,d,False)]==["4"*20,"1"*20]
        summary=h.summary(root)
        assert summary["legacy_undo_matches"]==2
        assert summary["cleaned_undo_matches"]==2 and summary["discarded_actions"]==19
        assert {p.name for p,d in rows}=={str(i)*20 for i in range(1,6)}
        assert set(h.load_samples(root,False,np.random.default_rng(42))[2])=={"4"*20,"1"*20}
    print("HUMAN REPLAY: legacy undo quarantine, revised journal and stale tail rejection PASS")


def wide_matches():
    with tempfile.TemporaryDirectory() as t:
        root=Path(t)
        def save(path,d): (path/"human-result.json").write_text(json.dumps(d))
        # Historical nine-opponent wins were never captured (not an undo bug).
        old,d=create(root,"1"*20,bots=9,size=9,source="android")
        d.update(compatible=False,eligible=False,invalid="undo",family_rows=0,spatial_rows=0)
        save(old,d)
        for name in h.NAMES:(old/name).unlink()
        old2,d=create(root,"2"*20,bots=9,size=9,source="android")
        d.update(recording_revision=2,undo_count=0,discarded_actions=0,compatible=False,eligible=False,invalid="unsupported_rules")
        save(old2,d)
        for i,bots in ((3,9),(4,15)):
            p,d=create(root,str(i)*20,bots=bots,size=9,source="android" if i==3 else "browser")
            d.update(recording_revision=3,undo_count=1,discarded_actions=3)
            save(p,d)
            assert h.qualified(d) and h.verified(p,d,False)
            assert not h.qualified(dict(d,recording_revision=2))
            assert not h.qualified(dict(d,bots=16))
        summary=h.summary(root)
        assert summary["qualified_games"]==2 and summary["legacy_opponent_limit_matches"]==2 and summary["legacy_undo_matches"]==0
        assert {x["exclusion_reason"] for x in summary["recent"]}=={"","legacy_opponent_limit"}
    print("HUMAN REPLAY: 9 and 15 opponents, legacy cap, neutral slot and archive exclusion PASS")


def archive_rotation():
    with tempfile.TemporaryDirectory() as t:
        root=Path(t)
        # 72 actual, independently seeded matches; many sit outside the
        # old 36-record candidate window. Rows encode test-visible positions.
        for i in range(72):
            path,d=create(root,f"{i+1:020x}",seed=1000+i,size=(1,2,4,9)[i%4],bots=1+i%5,
                stamp=1000+i,tag=i,source="android" if i%2 else "browser")
            os.utime(path/"human-result.json",ns=(10**12+i,10**12+i))
        games=h.manifests(root);by_id={p.name:d for p,d in games}
        train_pool={p.name for p,d in games if not h.is_holdout(d)}
        hold_pool={p.name for p,d in games if h.is_holdout(d)}
        assert len(train_pool)>h.MAX_GAMES and hold_pool
        recent={p.name for p,d in games[:36]}
        all_train=set();all_hold=set()
        for rotation in range(1+(len(train_pool)+h.MAX_GAMES-1)//h.MAX_GAMES+len(hold_pool)//h.MAX_HOLDOUT_GAMES):
            info={}
            tr,te,ids=h.load_samples(root,False,np.random.default_rng(42+rotation),
                rows=games,details=info,rotation=rotation,prefer_newest=False)
            selected_train=set(info["training_ids"]);selected_hold=set(info["holdout_ids"])
            assert 0<len(selected_train)<=h.MAX_GAMES and 0<len(selected_hold)<=h.MAX_HOLDOUT_GAMES
            assert selected_train<=train_pool and selected_hold<=hold_pool
            assert not ({h.scenario(by_id[x]) for x in selected_train}&{h.scenario(by_id[x]) for x in selected_hold})
            assert info["holdout_mode"]=="whole_game" and info["checked_games"]<=(h.MAX_GAMES+h.MAX_HOLDOUT_GAMES)*h.VERIFY_FACTOR
            assert all(len(a)<=768 and (a[:,1]<24).all() for a in tr)
            assert all(len(a)<=256 for a in te)
            assert set(ids)==selected_train|selected_hold
            assert info["training_sources"].keys()<= {"android","browser"}
            all_train.update(selected_train);all_hold.update(selected_hold)
        assert all_train==train_pool,(len(all_train),len(train_pool))
        assert all_hold==hold_pool
        assert all_train-recent
        # An old match delivered offline only now is treated as a fresh arrival.
        delayed_id=next(x for x in sorted(train_pool) if x not in recent)
        os.utime(root/"play-sessions"/delayed_id/"human-result.json",ns=(10**15,10**15))
        info={}
        h.load_samples(root,False,np.random.default_rng(42),details=info,rotation=8,prefer_newest=True)
        assert delayed_id in info["training_ids"]
        # Repeated seed/size/bots goes into the same split even on a different device.
        row=by_id[delayed_id]
        _,dup=create(root,"e"*20,seed=row["seed"],size=row["size"],bots=row["bots"],source="android")
        assert h.is_holdout(row)==h.is_holdout(dup)
        totals=h.summary(root)
        assert totals["qualified_games"]==73 and totals["training_pool"]+totals["holdout_pool"]==73
    with tempfile.TemporaryDirectory() as t:
        root=Path(t)
        p,d=create(root,"1"*20,tag=1)
        assert not h.is_holdout(d)
        info={}
        tr,te,_=h.load_samples(root,False,np.random.default_rng(19),details=info)
        assert info["holdout_mode"]=="reserved_tail"
        assert all((a[:,1]<24).all() for a in tr)
        assert all((a[:,1]>=24).all() for a in te)
        seed=next(i for i in range(1,100) if h.is_holdout(dict(seed=i,size=2,bots=1)))
        create(root,"2"*20,seed=seed,tag=2)
        info={}
        tr,te,_=h.load_samples(root,False,np.random.default_rng(20),details=info)
        assert info["holdout_mode"]=="whole_game" and info["training_ids"]==["1"*20]
        assert all((a[:,1]<24).all() and (a[:,2]==1).all() for a in tr)
        assert all((a[:,2]==2).all() for a in te)
    with tempfile.TemporaryDirectory() as t:
        root=Path(t)
        seed=next(i for i in range(1,100) if h.is_holdout(dict(seed=i,size=2,bots=1)))
        create(root,"1"*20,seed=seed)
        info={}
        assert h.load_samples(root,False,np.random.default_rng(42),details=info)==([],[],[])
        assert info["training_games"]==0 and info["holdout_pool"]==1
    print("HUMAN REPLAY: FULL ARCHIVE ROTATION / STABLE SCENARIO SPLIT / NEW ARRIVAL PRIORITY PASS")


def scheduling():
    from unittest.mock import patch
    import importlib.util
    first="a"*64;second="b"*64
    marker=h.attempted(None,first,100)
    assert h.due(None,first,100) and not h.due(marker,first,611)
    assert h.due(marker,first,612) and h.due(marker,second,101)
    assert h.next_due(marker)==612
    cfg=dict(human_ppo_offset=80,league=dict(branch="overall"))
    state=dict(ppo_games=110)
    progress=dict(ppo_games=30,human_replay_schedule=marker)
    h.commit_schedule(state,cfg,progress)
    assert h.schedule_for(state,cfg)==marker
    assert h.schedule_for(state,dict(league=dict(branch="war"))) is None
    assert h.schedule_for(state,{}) is None
    # Reapplying a checkpoint is idempotent and a cursor from another run is rejected.
    saved=json.dumps(state,sort_keys=True)
    h.commit_schedule(state,cfg,progress)
    h.commit_schedule(state,dict(cfg,human_ppo_offset=70),progress)
    h.commit_schedule(state,cfg,dict(progress,human_replay_schedule=dict(marker,at_ppo_games=120)))
    assert json.dumps(state,sort_keys=True)==saved

    spec=importlib.util.spec_from_file_location("parallel_replay_test",HERE/"parallel-trainer.py")
    parallel=importlib.util.module_from_spec(spec);spec.loader.exec_module(parallel)
    with tempfile.TemporaryDirectory() as t:
        root=Path(t);create(root,"1"*20)
        coord=SimpleNamespace(root=root,human_ppo_offset=80,human_schedule=None,
            human_learning={},human_history=[],optimizer=None,config={"seed":4},policy_version=0,pause_if_needed=lambda:None)
        def run(start,actual):parallel.Coordinator.update_human_replay(coord,None,start,actual)
        with patch.object(h,"improve",return_value=dict(status="accepted",accepted=True,games=1,samples=12)) as improve:
            run(0,20);assert improve.call_count==1 and coord.human_schedule["at_ppo_games"]==100
            run(20,20);assert improve.call_count==1 and coord.human_learning["retry_in_ppo_games"]==492
            # A new phone upload changes the fingerprint and bypasses cooldown.
            create(root,"2"*20,seed=13)
            run(40,20);assert improve.call_count==2 and coord.human_schedule["at_ppo_games"]==140
            # Simulate another cycle with the persisted schedule; not reset by restart.
            coord.human_ppo_offset=200;coord.human_learning={}
            run(0,20);assert improve.call_count==2 and coord.human_learning["status"]=="cooldown"
            run(432,20);assert improve.call_count==3 and improve.call_args.kwargs["prefer_newest"] is False
        with patch.object(h,"improve",return_value=dict(status="not_enough_ppo_anchors",accepted=False,games=0,samples=0)) as improve:
            old=dict(coord.human_schedule)
            create(root,"3"*20,seed=16)
            run(452,20);assert improve.call_count==1 and coord.human_schedule==old
        # Commit scheduler only when the associated checkpoint is verified.
        spec2=importlib.util.spec_from_file_location("continuous_replay_test",HERE/"train-forever.py")
        trainer=importlib.util.module_from_spec(spec2);spec2.loader.exec_module(trainer)
        run_dir=root/"runs"/"replay";run_dir.mkdir(parents=True)
        source=HERE.parent/"assets"/"ai"/"neural-policy.bin"
        raw=source.read_bytes();sha=hashlib.sha256(raw).hexdigest()
        (root/"champion.bin").write_bytes(raw);(root/"working-policy.bin").write_bytes(raw)
        (run_dir/"progress-policy.bin").write_bytes(raw)
        (run_dir/"progress-optimizer.pt").write_bytes(b"fixture Adam")
        state=dict(active="replay",ppo_games=1000,ppo_samples=0,champion_sha256=sha)
        journal=dict(checkpoint_schema=1,model_sha256=sha,optimizer_sha256=hashlib.sha256(b"fixture Adam").hexdigest(),
                     ppo_games=16,ppo_samples=40,human_replay_schedule=h.attempted(None,first,1016))
        (run_dir/"progress.json").write_text(json.dumps(journal))
        (run_dir/"config.json").write_text(json.dumps(dict(human_ppo_offset=1000)))
        trainer.recover(root,state)
        assert state["ppo_games"]==1016 and state["active"] is None
        assert h.schedule_for(state,{})==journal["human_replay_schedule"]
    print("HUMAN REPLAY: COOLDOWN / NEW CORPUS / RESTART / VERIFIED CHECKPOINT RECOVERY PASS")


def optimizer_test(deep=False):
    import torch
    from torch_policy import Policy,DeepPolicy
    torch.manual_seed(4);torch.set_num_threads(1)
    with tempfile.TemporaryDirectory() as t:
        root=Path(t);create(root,"1"*20,deep=deep)
        model=DeepPolicy(1536) if deep else Policy()
        if deep:assert sum(p.numel() for p in model.parameters())==5316373
        opt=SimpleNamespace(model=model,device=torch.device("cpu"),deep=deep)
        groups=[[],[]]
        for kind,w in enumerate(h.WIDTHS):
            # Real PPO metadata layout (six floats) followed by padded candidates.
            a=np.zeros((64,w+4),np.float32)
            a[:,0]=1;a[:,h.INPUTS]=7;a[:,h.INPUTS+1]=1;a[:,h.INPUTS+2]=.33
            if kind:a[:,h.INPUTS+6+60]=1
            groups[kind]=[(0,len(a),a)]
        rollouts=SimpleNamespace(counts=[64,64],groups=groups)
        before={k:v.clone() for k,v in model.state_dict().items()}
        r=h.improve(opt,root,rollouts,42)
        assert r["accepted"],r
        assert max(r["ppo_anchor_kl"])<=.015 and max(r["critic_shift"])<=.15 and sum(r["heldout_nll_after"])<sum(r["heldout_nll_before"]),r
        assert any(not torch.equal(v,before[k]) for k,v in model.state_dict().items())
        snapshot={k:v.clone() for k,v in model.state_dict().items()};changed=[False]
        def stop():
            # Sampling can now poll the watchdog as well. Interrupt only
            # after a genuine gradient update, not during dataset selection.
            if any(not torch.equal(v,snapshot[k]) for k,v in model.state_dict().items()):
                changed[0]=True
                raise KeyboardInterrupt
        try:h.improve(opt,root,rollouts,43,stop)
        except KeyboardInterrupt:pass
        else:raise AssertionError("Interrupt swallowed")
        assert changed[0] and all(torch.equal(v,snapshot[k]) for k,v in model.state_dict().items())
    print("HUMAN REPLAY: "+("AYN5 ULTRA" if deep else "AYN4")+" supervised two-head update, trust region and rollback PASS")
def backtracking_test():
    import torch
    from unittest.mock import patch
    torch.set_num_threads(1)
    class CoupledPolicy(torch.nn.Module):
        """One shared parameter with intentionally sensitive value head."""
        def __init__(self):
            super().__init__()
            self.weight=torch.nn.Parameter(torch.zeros(()))
        def forward(self,x,mask,candidates=None):
            width=h.ACTIONS if candidates is None else h.CANDIDATES
            indices=torch.arange(width,device=x.device)
            allowed=(mask[:,None] & (1<<indices))!=0
            logits=(self.weight*(indices==1).float()).expand(len(x),width)
            return logits.masked_fill(~allowed,-1e9), self.weight.expand(len(x))*30
    with tempfile.TemporaryDirectory() as t:
        root=Path(t);create(root,"1"*20)
        model=CoupledPolicy()
        opt=SimpleNamespace(model=model,device=torch.device("cpu"),deep=False)
        groups=[[],[]]
        for kind,w in enumerate(h.WIDTHS):
            a=np.zeros((32,w+4),np.float32)
            a[:,0]=1;a[:,h.INPUTS]=7;a[:,h.INPUTS+1]=1
            if kind:a[:,h.INPUTS+6+60]=1
            groups[kind]=[(0,len(a),a)]
        rollouts=SimpleNamespace(counts=[32,32],groups=groups)
        r=h.improve(opt,root,rollouts,42)
        assert r["accepted"] and r["applied_scale"]<1 and r["line_search_trials"]>1,r
        assert "critic_drift" in r["full_proposal"]["rejection_reasons"]
        assert max(r["critic_shift"])<=h.MAX_CRITIC_SHIFT and max(r["ppo_anchor_kl"])<=h.MAX_ANCHOR_KL,r
        assert not r["rejection_reasons"] and model.weight.item()>0
        # A conflicting held-out label cannot be accepted at any tested scale.
        model.weight.data.zero_()
        train,hold,ids=h.load_samples(root,False,np.random.default_rng(42))
        for a in hold:a[:,h.INPUTS+1]=0
        with patch.object(h,"load_samples",return_value=(train,hold,ids)):
            r=h.improve(opt,root,rollouts,42)
        assert not r["accepted"] and r["applied_scale"]==0 and model.weight.item()==0,r
        assert r["line_search_trials"]==len(h.BACKTRACK_SCALES),r
        # Interrupt after a trial has actually been shrunk, not before gradients.
        peak=[0.]
        def stop():
            value=model.weight.item()
            if 0<value<peak[0]:raise KeyboardInterrupt
            peak[0]=max(peak[0],value)
        try:h.improve(opt,root,rollouts,42,stop)
        except KeyboardInterrupt:pass
        else:raise AssertionError("Expected rollback during line search")
        assert model.weight.item()==0
    print("HUMAN REPLAY: critic-drift backtracking, contradictory holdout and interrupted trial rollback PASS")


if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--torch",action="store_true");a=p.parse_args()
    sampling()
    undo_journal_archive()
    wide_matches()
    archive_rotation()
    scheduling()
    if a.torch:
        optimizer_test()
        optimizer_test(deep=True)
        backtracking_test()
