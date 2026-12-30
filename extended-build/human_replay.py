"""Outcome-qualified human demonstrations, separate from PPO.
No human move is assigned an artificial old policy likelihood or a critic target.
A small supervised update is accepted only if it improves held-aside examples
without excessive policy drift on real PPO states (both decision heads).
"""
import hashlib
import json
import math
from pathlib import Path
import re

INPUTS, ACTIONS, CANDIDATES, FEATURES = 896, 19, 16, 60
WIDTHS = (INPUTS+2, INPUTS+2+CANDIDATES*FEATURES)
NAMES = ("human-family.bin", "human-spatial.bin")
MAX_BYTES = 96*1024*1024
MAX_GAMES = 12

def manifests(root):
    """Only final manifests are included; do not trust incomplete files or symlinks."""
    directory = Path(root)/"play-sessions"
    if directory.is_symlink() or not directory.is_dir():
        return []
    output = []
    try: paths=list(directory.iterdir())
    except OSError:return []
    for path in paths:
        if not re.fullmatch(r"[a-f0-9]{20}", path.name) or path.is_symlink() or not path.is_dir():
            continue
        file = path/"human-result.json"
        try:
            if file.is_symlink() or not file.is_file() or file.stat().st_size>8192:
                continue
            d = json.loads(file.read_text())
            if not isinstance(d,dict) or d.get("schema")!=1 or d.get("outcome") not in ("won","lost","abandoned"):
                continue
            if type(d.get("timestamp_ms")) is not int or not re.fullmatch(r"[a-f0-9]{64}",str(d.get("model_sha256",""))):
                continue
            if any(type(d.get(k)) is not int or d[k]<0 for k in ("actions","turns","skipped","family_rows","spatial_rows")):
                continue
            if any(type(d.get(k)) is not int for k in ("winner","size","bots","seed")):
                continue
            if type(d.get("eligible")) is not bool or type(d.get("compatible")) is not bool or not isinstance(d.get("invalid"),str):
                continue
            output.append((path,{k:d[k] for k in ("schema","outcome","winner","model_sha256","size","bots","seed","compatible","eligible","invalid","actions","turns","skipped","family_rows","spatial_rows","timestamp_ms","source") if k in d}))
        except (OSError,ValueError,TypeError):
            continue
    return sorted(output,key=lambda item:(item[1]["timestamp_ms"],item[0].name),reverse=True)

def summary(root):
    rows = manifests(root)
    return dict(matches=len(rows),android_matches=sum(d.get("source")=="android" for _,d in rows),wins=sum(d["outcome"]=="won" for _,d in rows),
                losses=sum(d["outcome"]=="lost" for _,d in rows),
                abandoned=sum(d["outcome"]=="abandoned" for _,d in rows),
                victories_available=sum(d.get("eligible") is True for _,d in rows),
                rows=sum(d["family_rows"]+d["spatial_rows"] for _,d in rows if d.get("eligible") is True),
                recent=[d for _,d in rows[:8]])

def verified(path,d,deep):
    """Pin source policy and ensure the capture layout matches current observation semantics."""
    if d.get("eligible") is not True or d.get("compatible") is not True or d["outcome"]!="won" or d.get("winner")!=0 or d["skipped"]*20>d["actions"] or d.get("invalid")!="":
        return False
    lengths=[d["family_rows"]*WIDTHS[0]*4,d["spatial_rows"]*WIDTHS[1]*4]
    if min(lengths)<=0 or sum(lengths)>MAX_BYTES:return False
    try:
        for i,name in enumerate(NAMES):
            f=path/name
            if f.is_symlink() or not f.is_file() or f.stat().st_size!=lengths[i]:return False
        source=path/"model.bin"
        if source.is_symlink() or not source.is_file() or source.stat().st_size>64*1024*1024:return False
        sha=hashlib.sha256()
        with source.open("rb") as f:
            if f.read(4)!=(b"AYN5" if deep else b"AYN4"):return False
            f.seek(0)
            for block in iter(lambda:f.read(1024*1024),b""):sha.update(block)
        return sha.hexdigest()==d["model_sha256"]
    except OSError:return False

def valid_rows(a,kind):
    import numpy as np
    if not np.isfinite(a).all():return False
    mask,action=a[:,INPUTS:INPUTS+2].T
    limit=CANDIDATES if kind else ACTIONS
    if (np.any(mask<1) or np.any(mask>=1<<limit) or np.any(action<0) or np.any(action>=limit)
        or np.any(mask!=np.floor(mask)) or np.any(action!=np.floor(action))):
        return False
    return bool(np.all(mask.astype(np.int64)&(1<<action.astype(np.int64))))

def load_samples(root,deep,rng,per_head=768):
    import numpy as np
    games=[(p,d) for p,d in manifests(root) if d.get("eligible") is True]
    # Search a bounded recent pool, then balance equally across games and heads.
    games=[(p,d) for p,d in games[:MAX_GAMES*3] if verified(p,d,deep)][:MAX_GAMES]
    train=[[],[]];test=[[],[]];accepted=[]
    per_game=max(8,per_head//max(1,len(games)))
    separate=len(games)>=3
    holdout_ids={p.name for p,d in games[::4]} if separate else set()
    for path,d in games:
        pairs=[]
        try:
            for kind,key in enumerate(("family_rows","spatial_rows")):
                n=d[key]
                if n<4:break
                data=np.memmap(path/NAMES[kind],dtype="<f4",mode="r",shape=(n,WIDTHS[kind]))
                # Split before training: disjoint samples, even if a small game.
                # Rare action families (e.g. defensive builds) should not disappear
                # beneath thousands of moves. Temper frequency compensation and
                # keep at most a 3x weight difference; actual labels stay unchanged.
                weights=None
                if kind==0:
                    labels=np.array(data[:,INPUTS+1],dtype=np.float32)
                    if not np.isfinite(labels).all() or np.any(labels<0) or np.any(labels>=ACTIONS) or np.any(labels!=np.floor(labels)):break
                    labels=labels.astype(np.int64)
                    counts=np.bincount(labels,minlength=ACTIONS)
                    weights=np.sqrt(counts.max()/counts[labels]).clip(1,3)
                    weights=weights/weights.sum()
                indices=rng.choice(n,min(n,per_game),replace=False,p=weights)
                a=np.array(data[indices],dtype=np.float32);del data
                if not valid_rows(a,kind):break
                if separate:pairs.append((a[:0],a) if path.name in holdout_ids else (a,a[:0]))
                else:
                    # Keep contiguous examples together where only one or two games exist.
                    a=a[np.argsort(indices)];sep=max(1,len(a)//4);pairs.append((a[:-sep],a[-sep:]))
            if len(pairs)!=2:continue
            for kind,(a,b) in enumerate(pairs):train[kind].append(a);test[kind].append(b)
            accepted.append(path.name)
        except (OSError,ValueError):continue
    return ([np.concatenate(x) for x in train],[np.concatenate(x) for x in test],accepted) if accepted and all(sum(len(a) for a in x)>0 for x in train+test) else ([],[],[])

def ppo_anchors(rollouts,rng,limit=192):
    """Bounded uniform real self-play sample, without iterating or allocating a permutation of all rows."""
    import numpy as np
    result=[]
    for kind,n in enumerate(rollouts.counts):
        if not n:
            result.append(np.empty((0,WIDTHS[kind]),dtype=np.float32));continue
        indices=np.sort(rng.choice(n,min(n,limit),replace=False))
        pieces=[]
        for lo,hi,data in rollouts.groups[kind]:
            select=indices[(indices>=lo)&(indices<hi)]-lo
            if not len(select):continue
            rows=np.array(data[select],dtype=np.float32)
            # PPO metadata contains 4 fields not present in the demonstration.
            pieces.append(np.concatenate((rows[:,:INPUTS+2],rows[:,INPUTS+6:]),axis=1))
        result.append(np.concatenate(pieces))
    return result

def improve(optimizer,root,rollouts,seed,interrupt=lambda:None):
    """Conservative behaviour cloning with a PPO-state trust region.
    Uses separate stateless SGD; the PPO Adam state is not overwritten.
    All CPU weights are restored if acceptance fails or the update is interrupted.
    """
    import numpy as np
    import torch
    from torch.nn import functional as F
    rng=np.random.default_rng(seed)
    train,test,games=load_samples(root,optimizer.deep,rng)
    result=dict(games=len(games),samples=0,accepted=False,status="no_eligible_wins")
    if not games:return result
    anchors=ppo_anchors(rollouts,rng)
    if any(len(a)<8 for a in anchors):
        return dict(result,status="not_enough_ppo_anchors")
    model=optimizer.model
    def tensors(a,kind):
        t=torch.as_tensor(a,device=optimizer.device)
        return t[:,:INPUTS],t[:,INPUTS].long(),t[:,INPUTS+1].long(),t[:,INPUTS+2:].reshape(-1,CANDIDATES,FEATURES) if kind else None
    data=[tensors(a,k) for k,a in enumerate(train)]
    hold=[tensors(a,k) for k,a in enumerate(test)]
    ref=[tensors(a,k) for k,a in enumerate(anchors)]
    def forward(d):
        x,m,y,c=d
        logits,value=model(x,m,c)
        return F.log_softmax(logits,dim=-1),value
    def nll(d):
        return float(F.nll_loss(forward(d)[0],d[2]))
    with torch.no_grad():
        before=[nll(d) for d in hold]
        anchor0=[tuple(t.detach() for t in forward(d)) for d in ref]
    def drift():
        with torch.no_grad():
            kl=[];value_shift=[]
            for d,(p,v) in zip(ref,anchor0):
                q,w=forward(d)
                kl.append(float((p.exp()*(p-q)).sum(-1).mean().clamp_min(0)))
                value_shift.append(float((w-v).abs().mean()))
            return kl,value_shift
    saved={k:v.detach().cpu().clone() for k,v in model.state_dict().items()}
    # No Adam moment reset, no extra large optimizer state in VRAM.
    step=torch.optim.SGD(model.parameters(),lr=.008)
    result.update(samples=sum(len(a) for a in train),heldout_samples=sum(len(a) for a in test),heldout_nll_before=before,status="rejected")
    try:
        for i in range(8):
            interrupt()
            step.zero_grad(set_to_none=True)
            kind=i%2;d=data[kind];idx=rng.choice(len(d[0]),min(96,len(d[0])),replace=False)
            idx=torch.as_tensor(idx,device=optimizer.device)
            batch=tuple(t[idx] if t is not None else None for t in d)
            ce=F.nll_loss(forward(batch)[0],batch[2])
            p,v=anchor0[kind];q,w=forward(ref[kind])
            regularization=(p.exp()*(p-q)).sum(-1).mean()+.1*F.smooth_l1_loss(w,v)
            loss=ce+2*regularization
            if not torch.isfinite(loss):raise ValueError("Nonfinite human objective")
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(),.75,error_if_nonfinite=True)
            step.step()
            kl,shift=drift()
            if any(not math.isfinite(x) or x>.015 for x in kl) or any(not math.isfinite(x) or x>.15 for x in shift):
                break
        with torch.no_grad():after=[nll(d) for d in hold]
        kl,shift=drift()
        if not all(math.isfinite(x) for x in after+kl+shift):
            result["status"]="nonfinite_update"
            return result
        result.update(heldout_nll_after=after,ppo_anchor_kl=kl,critic_shift=shift)
        # Both decision heads protected. A small reduction must be measurable.
        if (all(x<=.015 for x in kl) and all(x<=.15 for x in shift)
                and all(a<=b+.005 for a,b in zip(after,before)) and sum(after)<sum(before)-.0001):
            result.update(accepted=True,status="accepted")
        return result
    finally:
        if not result["accepted"]:model.load_state_dict(saved)
        step.zero_grad(set_to_none=True)
