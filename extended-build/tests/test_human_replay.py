"""Contract tests for truthful, outcome-qualified replay and conservative update."""
import argparse
import hashlib
import json
from pathlib import Path
import tempfile
import sys
import numpy as np
from types import SimpleNamespace
HERE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(HERE))
import human_replay as h

def create(root,name,outcome="won",bad=False,deep=False):
    p=root/"play-sessions"/name;p.mkdir(parents=True)
    model=(b"AYN5" if deep else b"AYN4")+b"fixture"
    (p/"model.bin").write_bytes(model)
    m=dict(schema=1,outcome=outcome,winner=0 if outcome=="won" else 1,compatible=True,eligible=True,
           invalid="",skipped=0,actions=64,turns=6,family_rows=32,spatial_rows=32,timestamp_ms=1000,
           model_sha256=hashlib.sha256(model).hexdigest(),size=2,bots=1,seed=12)
    for k,w in enumerate(h.WIDTHS):
        a=np.zeros((32,w),dtype="<f4")
        a[:,0]=1;a[:,h.INPUTS]=7;a[:,h.INPUTS+1]=1
        if k:a[:,h.INPUTS+2+60]=1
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

def optimizer_test():
    import torch
    from torch_policy import Policy
    torch.manual_seed(4);torch.set_num_threads(1)
    with tempfile.TemporaryDirectory() as t:
        root=Path(t);create(root,"1"*20)
        model=Policy()
        opt=SimpleNamespace(model=model,device=torch.device("cpu"),deep=False)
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
        snapshot={k:v.clone() for k,v in model.state_dict().items()};calls=[0]
        def stop():
            calls[0]+=1
            if calls[0]==3:raise KeyboardInterrupt
        try:h.improve(opt,root,rollouts,43,stop)
        except KeyboardInterrupt:pass
        else:raise AssertionError("Interrupt swallowed")
        assert all(torch.equal(v,snapshot[k]) for k,v in model.state_dict().items())
    print("HUMAN REPLAY: supervised two-head update, trust region and rollback PASS")
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--torch",action="store_true");a=p.parse_args()
    sampling()
    if a.torch:optimizer_test()
