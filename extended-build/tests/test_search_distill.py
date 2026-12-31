"""MCTS labels: exact legal rows, split by paired seed, guarded update and rollback."""
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import numpy as np
import human_replay as h
import search_distill as sd
import training_profile as p

def fixtures(root):
    results=[]
    for i in range(sd.TEACHER_GAMES):
        paths=[]
        for k,w in enumerate(h.WIDTHS):
            a=np.zeros((12,w),np.float32)
            a[:,0]=1;a[:,h.INPUTS]=7;a[:,h.INPUTS+1]=1
            if k:a[:,h.INPUTS+2+60]=1
            f=root/f"{i}-{k}.bin";a.astype("<f4").tofile(f);paths.append(f)
        results.append(dict(index=i,search_paths=paths,search_teacher=dict(qualified=True,
            actual_win=i%2==0,margin=.15,calls=8,changed=12,errors=0,family=12,spatial=12)))
    return results

def main():
    import torch
    from torch_policy import Policy
    torch.manual_seed(4);torch.set_num_threads(1)
    assert p.preset("autonomous")["search_distill"] and not p.preset()["search_distill"]
    old=p.preset("autonomous");del old["search_distill"]
    assert p.validate(old)["search_distill"]
    assert not p.validate(dict(old,search_distill=False))["search_distill"]
    with tempfile.TemporaryDirectory() as td:
        r=fixtures(Path(td));train,test,stats=sd.datasets(r)
        assert [len(a) for a in train]==[48,48] and [len(a) for a in test]==[48,48]
        assert stats["actual_wins"]==stats["capped_wins"]==4
        r[0]["search_teacher"]["qualified"]=False
        try:sd.datasets(r)
        except ValueError:pass
        else:raise AssertionError("Accepted labels from lost game")
        r[0]["search_teacher"]["qualified"]=True
        groups=[]
        for k,w in enumerate(h.WIDTHS):
            a=np.zeros((64,w+4),np.float32)
            a[:,0]=1;a[:,h.INPUTS]=7;a[:,h.INPUTS+1]=1
            if k:a[:,h.INPUTS+6+60]=1
            groups.append([(0,len(a),a)])
        rollouts=SimpleNamespace(counts=[64,64],groups=groups)
        model=Policy();opt=SimpleNamespace(model=model,device=torch.device("cpu"))
        before={k:v.clone() for k,v in model.state_dict().items()}
        calls=[]
        def refuse(info):
            calls.append(info)
            assert any(not torch.equal(v,before[k]) for k,v in model.state_dict().items())
            return False
        rejected=sd.improve(opt,rollouts,r,42,lambda:None,refuse)
        assert calls and rejected["status"]=="duel_rejected" and not rejected["accepted"],rejected
        assert all(torch.equal(v,before[k]) for k,v in model.state_dict().items())
        def interrupt(info):raise KeyboardInterrupt
        try:sd.improve(opt,rollouts,r,42,lambda:None,interrupt)
        except KeyboardInterrupt:pass
        else:raise AssertionError("Interrupted duel not propagated")
        assert all(torch.equal(v,before[k]) for k,v in model.state_dict().items())
        accepted=sd.improve(opt,rollouts,r,42,lambda:None,lambda _:True)
        assert accepted["accepted"] and accepted["samples"]==96,accepted
        assert max(accepted["ppo_anchor_kl"])<=h.MAX_ANCHOR_KL
        assert any(not torch.equal(v,before[k]) for k,v in model.state_dict().items())
        duel=[dict(index=i,safety_stops=0,metrics=dict(wins=i%2,baselineWins=1-i%2,
            actualWins=i%2,actualGames=1,modelShare=.5,baselineShare=.5)) for i in range(sd.DUEL_GAMES)]
        assert sd.duel_accept(duel)["accepted"]
        duel[0]["metrics"]["modelShare"]=.1
        assert not sd.duel_accept(duel)["accepted"]
    print("MCTS DISTILL: paired split / outcome filter / legal labels / accepted update / real-duel rejection and interrupted rollback PASS")

if __name__=="__main__":main()
