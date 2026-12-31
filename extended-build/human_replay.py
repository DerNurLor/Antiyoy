"""Outcome-qualified human demonstrations, separate from PPO.
No human move is assigned an artificial old policy likelihood or a critic target.
A small supervised update is accepted only if it improves held-aside examples
without excessive policy drift on real PPO states (both decision heads).
"""
from collections import Counter, defaultdict, deque
import hashlib
import json
import math
import os
from pathlib import Path
import re

INPUTS, ACTIONS, CANDIDATES, FEATURES = 896, 19, 16, 60
WIDTHS = (INPUTS+2, INPUTS+2+CANDIDATES*FEATURES)
NAMES = ("human-family.bin", "human-spatial.bin")
MAX_BYTES = 96*1024*1024
LEGACY_MAX_OPPONENTS = 5
MAX_OPPONENTS = 15  # 16 actual country slots in AYN4/AYN5, neutral excluded
MAX_GAMES = 12  # training games per update, not a limit on the archive
MAX_HOLDOUT_GAMES = 4
VERIFY_FACTOR = 4
REUSE_INTERVAL_PPO_GAMES = 512
SCHEDULE_VERSION = 2


def scenario(d):
    return d["seed"],d["size"],d["bots"]


def source_kind(d):
    return "android" if d.get("source")=="android" else "browser"


def is_holdout(d):
    # Stable across sessions, dataset growth, restart and map-source changes:
    # replays of the same (seed, size, bots) never cross the split.
    key="human-split-v2:%d:%d:%d"%scenario(d)
    return int.from_bytes(hashlib.sha256(key.encode()).digest()[:8],"big")%5==0


def recording_metadata_valid(d):
    # v1 legacy records have no journal metadata. A legacy undo was permanently
    # invalidated and its missing observations cannot be recovered from counters.
    keys=("recording_revision","undo_count","discarded_actions")
    if not any(k in d for k in keys):
        return True
    return (type(d.get("recording_revision")) is int and d["recording_revision"] in (2,3)
            and all(type(d.get(k)) is int and 0<=d[k]<=10**15 for k in keys[1:])
            and (d["undo_count"]>0 or d["discarded_actions"]==0))


def qualified(d):
    return (recording_metadata_valid(d) and d.get("eligible") is True and d.get("compatible") is True
            and d.get("outcome")=="won" and d.get("winner")==0
            and d.get("invalid")=="" and d["skipped"]*20<=d["actions"]
            and d["size"] in (1,2,4,9,16,36,64) and 1<=d["bots"]<=MAX_OPPONENTS
            and (d["bots"]<=LEGACY_MAX_OPPONENTS or d.get("recording_revision")==3)
            and min(d["family_rows"],d["spatial_rows"])>=4
            and sum(d[k]*w*4 for k,w in zip(("family_rows","spatial_rows"),WIDTHS))<=MAX_BYTES)


def corpus(rows):
    # Only metadata is scanned here. File hashes are checked on selected
    # games, not on every PPO boundary. Ordering/timestamps alone do not
    # determine the partition or the rotation.
    games=[(p,d) for p,d in rows if qualified(d)]
    checksum=hashlib.sha256()
    for path,d in sorted(games,key=lambda item:item[0].name):
        checksum.update(path.name.encode("ascii"))
        checksum.update(json.dumps(d,sort_keys=True,separators=(",",":")).encode())
        checksum.update(b"\n")
    return games,checksum.hexdigest()


def schedule_key(config):
    league=config.get("league")
    if isinstance(league,dict) and league.get("mode")=="autonomous":return "autonomous"
    if isinstance(league,dict) and league.get("branch") in ("overall","economy","defense","war"):
        return "league:"+league["branch"]
    if config.get("experiment"):
        focus=config.get("experiment_focus")
        return "experiment:"+(focus if focus in ("economy","defense","war") else "balanced")
    return "main"


def valid_schedule(marker):
    if (isinstance(marker,dict) and type(marker.get("schema")) is int and marker["schema"]==SCHEDULE_VERSION
            and isinstance(marker.get("fingerprint"),str) and re.fullmatch(r"[a-f0-9]{64}",marker["fingerprint"])
            and type(marker.get("at_ppo_games")) is int and marker["at_ppo_games"]>=0
            and type(marker.get("attempts")) is int and marker["attempts"]>=1):
        return {k:marker[k] for k in ("schema","fingerprint","at_ppo_games","attempts")}
    return None


def schedule_for(state,config):
    ledger=state.get("human_replay_schedule",{})
    marker=valid_schedule(ledger.get(schedule_key(config))) if isinstance(ledger,dict) else None
    total=state.get("ppo_games",0)
    return marker if marker and type(total) is int and marker["at_ppo_games"]<=total else None


def due(marker,fingerprint,at):
    marker=valid_schedule(marker)
    return (not marker or marker["fingerprint"]!=fingerprint
            or at-marker["at_ppo_games"]>=REUSE_INTERVAL_PPO_GAMES)


def attempted(marker,fingerprint,at):
    prior=valid_schedule(marker)
    return dict(schema=SCHEDULE_VERSION,fingerprint=fingerprint,at_ppo_games=at,
                attempts=1+(prior["attempts"] if prior else 0))


def next_due(marker):
    marker=valid_schedule(marker)
    return marker["at_ppo_games"]+REUSE_INTERVAL_PPO_GAMES if marker else None


def commit_schedule(state,config,progress):
    # Called only by the continuous trainer after a completed or recovered
    # checkpoint. Do not write a separate ahead-of-checkpoint usage ledger.
    marker=valid_schedule(progress.get("human_replay_schedule"))
    base=config.get("human_ppo_offset")
    games=progress.get("ppo_games")
    if not marker or type(base) is not int or type(games) is not int or base<0 or games<0:
        return
    total=state.get("ppo_games",0)
    if type(total) is not int or base+games!=total or not base<marker["at_ppo_games"]<=total:return
    old=schedule_for(state,config)
    if old and marker["at_ppo_games"]<=old["at_ppo_games"]:return
    if not isinstance(state.get("human_replay_schedule"),dict):state["human_replay_schedule"]={}
    state.setdefault("human_replay_schedule",{})[schedule_key(config)]=marker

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
            if not isinstance(d,dict) or type(d.get("schema")) is not int or d["schema"]!=1 or d.get("outcome") not in ("won","lost","abandoned"):
                continue
            if type(d.get("timestamp_ms")) is not int or not isinstance(d.get("model_sha256"),str) or not re.fullmatch(r"[a-f0-9]{64}",d["model_sha256"]):
                continue
            if any(type(d.get(k)) is not int or d[k]<0 for k in ("actions","turns","skipped","family_rows","spatial_rows")):
                continue
            if any(type(d.get(k)) is not int for k in ("winner","size","bots","seed")):
                continue
            if type(d.get("eligible")) is not bool or type(d.get("compatible")) is not bool or not isinstance(d.get("invalid"),str):
                continue
            if not recording_metadata_valid(d):continue
            output.append((path,{k:d[k] for k in ("schema","outcome","winner","model_sha256","size","bots","seed","compatible","eligible","invalid","actions","turns","skipped","family_rows","spatial_rows","timestamp_ms","source","recording_revision","undo_count","discarded_actions") if k in d}))
        except (OSError,ValueError,TypeError):
            continue
    return sorted(output,key=lambda item:(item[1]["timestamp_ms"],item[0].name),reverse=True)

def exclusion_reason(d):
    if qualified(d):return ""
    # Revision 1/2 clients could not capture these scenarios. The original
    # unsupported_rules flag was also overwritten by undo in revision 1.
    if d.get("recording_revision")!=3 and d.get("bots",0)>LEGACY_MAX_OPPONENTS:
        return "legacy_opponent_limit"
    if not d.get("compatible"):return "unsupported_rules"
    if d.get("invalid"):
        return "legacy_undo" if d["invalid"]=="undo" else d["invalid"]
    if d.get("outcome")!="won":return d.get("outcome","not_won")
    if min(d["family_rows"],d["spatial_rows"])<4:return "too_few_examples"
    if d["skipped"]*20>d["actions"]:return "too_many_skipped"
    return "ineligible"


def summary(root):
    rows = manifests(root)
    eligible=[(p,d) for p,d in rows if qualified(d)]
    heldout=sum(is_holdout(d) for _,d in eligible)
    return dict(matches=len(rows),android_matches=sum(d.get("source")=="android" for _,d in rows),wins=sum(d["outcome"]=="won" for _,d in rows),
                losses=sum(d["outcome"]=="lost" for _,d in rows),
                abandoned=sum(d["outcome"]=="abandoned" for _,d in rows),
                victories_available=len(eligible),
                legacy_undo_matches=sum(exclusion_reason(d)=="legacy_undo" for _,d in rows),
                legacy_opponent_limit_matches=sum(exclusion_reason(d)=="legacy_opponent_limit" for _,d in rows),
                cleaned_undo_matches=sum(d.get("undo_count",0)>0 and d["invalid"]=="" for _,d in rows),
                discarded_actions=sum(d.get("discarded_actions",0) for _,d in rows),
                qualified_games=len(eligible),training_pool=len(eligible)-heldout,holdout_pool=heldout,
                scenario_count=len({scenario(d) for _,d in eligible}),
                rows=sum(d["family_rows"]+d["spatial_rows"] for _,d in eligible),
                recent=[dict(d,exclusion_reason=exclusion_reason(d),partition=("holdout" if is_holdout(d) else "train") if qualified(d) else "excluded") for _,d in rows[:8]])

def verified(path,d,deep,hash_cache=None):
    """Pin source policy and ensure the capture layout matches current observation semantics."""
    if not qualified(d):return False
    lengths=[d["family_rows"]*WIDTHS[0]*4,d["spatial_rows"]*WIDTHS[1]*4]
    if min(lengths)<=0 or sum(lengths)>MAX_BYTES:return False
    try:
        for i,name in enumerate(NAMES):
            f=path/name
            if f.is_symlink() or not f.is_file() or f.stat().st_size!=lengths[i]:return False
        source=path/"model.bin"
        if source.is_symlink() or not source.is_file() or source.stat().st_size>64*1024*1024:return False
        with source.open("rb") as f:
            stat=os.fstat(f.fileno())
            if stat.st_size>64*1024*1024:return False
            key=(stat.st_dev,stat.st_ino,stat.st_size,stat.st_mtime_ns,stat.st_ctime_ns,deep)
            if hash_cache is not None and key in hash_cache:
                return hash_cache[key]==d["model_sha256"]
            if f.read(4)!=(b"AYN5" if deep else b"AYN4"):return False
            sha=hashlib.sha256()
            f.seek(0)
            for block in iter(lambda:f.read(1024*1024),b""):sha.update(block)
            digest=sha.hexdigest()
            if hash_cache is not None:hash_cache[key]=digest
        return digest==d["model_sha256"]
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

def replay_order(games,rng,rotation=None,prefer_newest=True,stride=1):
    """Newest arrivals first, then rotate scenarios/sources over the whole archive.

    Only inexpensive metadata is ordered; verification is capped by the caller.
    Use server-side manifest mtime for newly arrived offline Android games.
    """
    if not games:return []
    def arrived(item):
        try:return (item[0].joinpath("human-result.json").stat().st_mtime_ns,item[0].name)
        except OSError:return (0,item[0].name)
    # A few newly arrived, different scenarios get priority; most slots
    # remain available for the long-term rotating archive.
    newest=[];seen=set()
    if prefer_newest:
        for path,d in sorted(games,key=arrived,reverse=True):
            if scenario(d) in seen:continue
            newest.append((path,d));seen.add(scenario(d))
            if len(newest)>=3:break
    recent_paths={p for p,d in newest}
    buckets=defaultdict(list)
    for path,d in games:
        if path not in recent_paths:buckets[(d["size"],d["bots"],source_kind(d))].append((path,d))
    keys=sorted(buckets)
    if rotation is None:rng.shuffle(keys)
    for key in keys:
        items=buckets[key]
        if rotation is None:rng.shuffle(items)
        else:items.sort(key=lambda g:hashlib.sha256(g[0].name.encode("ascii")).digest())
        buckets[key]=deque(items)
    archive=[]
    while keys:
        next_keys=[]
        for key in keys:
            archive.append(buckets[key].popleft())
            if buckets[key]:next_keys.append(key)
        keys=next_keys
    if rotation is not None and archive:
        # In a static archive, non-overlapping windows eventually visit every
        # scenario instead of repeatedly selecting the same recent games.
        offset=(rotation*max(1,stride))%len(archive)
        archive=archive[offset:]+archive[:offset]
    return newest+archive


def reserve_tail(n):
    return n-max(1,n//4)


def sample_game(path,d,mode,limit,rng):
    import numpy as np
    pairs=[]
    for kind,key in enumerate(("family_rows","spatial_rows")):
        n=d[key]
        lo,hi=(0,reserve_tail(n)) if mode=="train" else (reserve_tail(n),n) if mode=="tail" else (0,n)
        length=hi-lo
        if n<4 or length<1:return None
        data=np.memmap(path/NAMES[kind],dtype="<f4",mode="r",shape=(n,WIDTHS[kind]))
        # Action balancing is estimated only on the training partition.
        # The reserved tail is never used for weighting or sampling gradients.
        weights=None
        if kind==0 and mode=="train":
            labels=np.array(data[lo:hi,INPUTS+1],dtype=np.float32)
            if not np.isfinite(labels).all() or np.any(labels<0) or np.any(labels>=ACTIONS) or np.any(labels!=np.floor(labels)):
                return None
            labels=labels.astype(np.int64)
            counts=np.bincount(labels,minlength=ACTIONS)
            weights=np.sqrt(counts.max()/counts[labels]).clip(1,3)
            weights=weights/weights.sum()
        # Stable uniform heldout sample; independent of the run's RNG.
        choice=rng if mode=="train" else np.random.default_rng(int.from_bytes(
            hashlib.sha256(f"human-heldout-v2:{path.name}:{mode}:{kind}".encode()).digest()[:8],"big"))
        indices=choice.choice(length,min(length,limit),replace=False,p=weights)+lo
        a=np.array(data[indices],dtype=np.float32);del data
        if not valid_rows(a,kind):return None
        pairs.append(a)
    return pairs


def load_samples(root,deep,rng,per_head=768,*,rows=None,details=None,rotation=None,prefer_newest=True,interrupt=lambda:None):
    """Bounded balanced updates; a rotating archive and a permanent split.

    Whole heldout scenarios are preferred. With a sparse archive, the final
    quarter of every training game's chronology is permanently excluded from
    gradients and can serve as a weaker fallback evaluation.
    """
    import numpy as np
    if type(per_head) is not int or per_head<8:raise ValueError("Invalid human replay sample budget")
    games=[(p,d) for p,d in (manifests(root) if rows is None else rows) if qualified(d)]
    training=[g for g in games if not is_holdout(g[1])]
    heldout=[g for g in games if is_holdout(g[1])]
    train=[[],[]];test=[[],[]];chosen_train=[];chosen_hold=[];cache={}
    train_count=min(MAX_GAMES,len(training),max(1,per_head//8))
    test_budget=max(8,per_head//3)
    hold_count=min(MAX_HOLDOUT_GAMES,len(heldout),max(1,test_budget//4))
    checked=0

    def collect(candidates,count,budget,mode,out,selected):
        nonlocal checked
        if not count:return
        ordered=replay_order(candidates,rng,rotation,prefer_newest,count)
        # One sample of each scenario before considering duplicate seeds.
        unique=[];duplicates=[];seen=set()
        for item in ordered:
            k=scenario(item[1])
            (duplicates if k in seen else unique).append(item)
            seen.add(k)
        for path,d in (unique+duplicates)[:count*VERIFY_FACTOR]:
            if len(selected)>=count:break
            checked+=1
            interrupt()
            if not verified(path,d,deep,cache):continue
            try:pairs=sample_game(path,d,mode,max(1,budget//count),rng)
            except (OSError,ValueError):continue
            if pairs is None:continue
            for kind,a in enumerate(pairs):out[kind].append(a)
            selected.append((path,d))

    collect(training,train_count,per_head,"train",train,chosen_train)
    collect(heldout,hold_count,test_budget,"whole",test,chosen_hold)
    mode="whole_game" if chosen_hold else "reserved_tail"
    if not chosen_hold and chosen_train:
        # Fixed chronological tail: unlike a shuffled row split, a sample can
        # never be validation today and training tomorrow.
        for path,d in chosen_train:
            interrupt()
            try:pairs=sample_game(path,d,"tail",max(1,test_budget//len(chosen_train)),rng)
            except (OSError,ValueError):continue
            if pairs is None:continue
            for kind,a in enumerate(pairs):test[kind].append(a)
            chosen_hold.append((path,d))
    if details is not None:
        details.update(eligible_games=len(games),training_pool=len(training),holdout_pool=len(heldout),
            training_games=len(chosen_train),holdout_games=len(chosen_hold),holdout_mode=mode if chosen_hold else "none",
            checked_games=checked,training_ids=[p.name for p,d in chosen_train],
            holdout_ids=[p.name for p,d in chosen_hold],
            scenario_count=len({scenario(d) for _,d in chosen_train}),
            training_sources=dict(Counter(source_kind(d) for _,d in chosen_train)),
            training_map_sizes=dict(Counter(str(d["size"]) for _,d in chosen_train)),
            training_bot_counts=dict(Counter(str(d["bots"]) for _,d in chosen_train)))
    if not all(train+test):return [],[],[]
    ids=list(dict.fromkeys(p.name for p,d in chosen_train+chosen_hold))
    return [np.concatenate(a) for a in train],[np.concatenate(a) for a in test],ids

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

MAX_ANCHOR_KL = .015
MAX_CRITIC_SHIFT = .15
MAX_HEAD_NLL_REGRESSION = .005
MIN_NLL_GAIN = .0001
BACKTRACK_SCALES = (1., .5, .25, .125, .0625)


def assess_update(before,after,kl,shift):
    if not all(math.isfinite(x) for x in before+after+kl+shift):
        return ["nonfinite"]
    reasons=[]
    if any(x>MAX_ANCHOR_KL for x in kl):reasons.append("policy_drift")
    if any(x>MAX_CRITIC_SHIFT for x in shift):reasons.append("critic_drift")
    if any(a>b+MAX_HEAD_NLL_REGRESSION for a,b in zip(after,before)):reasons.append("head_regression")
    if sum(after)>=sum(before)-MIN_NLL_GAIN:reasons.append("no_heldout_gain")
    return reasons


def improve(optimizer,root,rollouts,seed,interrupt=lambda:None,*,rows=None,rotation=None,prefer_newest=True):
    """Conservative behaviour cloning with a PPO-state trust region.
    Uses separate stateless SGD; the PPO Adam state is not overwritten.
    Backtrack a rejected finite proposal along its original update direction;
    no acceptance threshold is weakened. All weights are restored on rejection
    or interruption, and the PPO optimizer state is not changed.
    """
    import numpy as np
    import torch
    from torch.nn import functional as F
    rng=np.random.default_rng(seed)
    result=dict(games=0,samples=0,accepted=False,status="no_eligible_wins")
    if any(n<8 for n in rollouts.counts):
        return dict(result,status="not_enough_ppo_anchors")
    train,test,games=load_samples(root,optimizer.deep,rng,rows=rows,details=result,rotation=rotation,prefer_newest=prefer_newest,interrupt=interrupt)
    result["games"]=len(games)
    if not games:
        if result.get("eligible_games") and not result.get("training_games"):
            result["status"]="no_training_partition"
        elif result.get("training_games"):
            result["status"]="no_validation_examples"
        return result
    return improve_samples(optimizer,rollouts,rng,train,test,result,interrupt)


def improve_samples(optimizer,rollouts,rng,train,test,result,interrupt=lambda:None,*,approve=None):
    """Shared supervised trust-region update; source data never enters PPO.
    approve may run an independent real-game gate while rollback is still armed.
    """
    import math
    import torch
    from torch.nn import functional as F
    anchors=ppo_anchors(rollouts,rng)
    if any(len(a)<8 for a in anchors):
        return dict(result,status="not_enough_ppo_anchors")
    kinds=[k for k in range(2) if len(train[k])>=8 and len(test[k])>=8]
    if not kinds:return dict(result,status="not_enough_heldout_examples")
    model=optimizer.model
    def tensors(a,kind):
        t=torch.as_tensor(a,device=optimizer.device)
        return t[:,:INPUTS],t[:,INPUTS].long(),t[:,INPUTS+1].long(),t[:,INPUTS+2:].reshape(-1,CANDIDATES,FEATURES) if kind else None
    data=[tensors(a,k) for k,a in enumerate(train)]
    hold=[tensors(test[k],k) for k in kinds]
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
    if not all(math.isfinite(x) for x in before):
        return dict(result,status="nonfinite_update",rejection_reasons=["nonfinite"])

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
    result.update(samples=sum(len(train[k]) for k in kinds),heldout_samples=sum(len(test[k]) for k in kinds),trained_heads=kinds,heldout_nll_before=before,status="rejected")
    try:
        for i in range(8):
            interrupt()
            step.zero_grad(set_to_none=True)
            kind=kinds[i%len(kinds)];d=data[kind];idx=rng.choice(len(d[0]),min(96,len(d[0])),replace=False)
            idx=torch.as_tensor(idx,device=optimizer.device)
            batch=tuple(t[idx] if t is not None else None for t in d)
            ce=F.nll_loss(forward(batch)[0],batch[2])
            p,v=anchor0[kind];q,w=forward(ref[kind])
            regularization=(p.exp()*(p-q)).sum(-1).mean()+.1*F.smooth_l1_loss(w,v)
            loss=ce+2*regularization
            if not torch.isfinite(loss):raise ValueError("Nonfinite supervised objective")
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(),.75,error_if_nonfinite=True)
            step.step()
            kl,shift=drift()
            if any(not math.isfinite(x) or x>MAX_ANCHOR_KL for x in kl) or any(not math.isfinite(x) or x>MAX_CRITIC_SHIFT for x in shift):
                break
        proposal=None
        result.update(applied_scale=0.,line_search_trials=0)
        for scale in BACKTRACK_SCALES:
            interrupt()
            if scale!=1.:
                if proposal is None:
                    # Only allocate a second CPU snapshot on a failed full-size
                    # proposal. Interpolate from the same immutable endpoints,
                    # never repeatedly shrink an already shrunken proposal.
                    proposal={k:v.detach().cpu().clone() for k,v in model.state_dict().items()}
                with torch.no_grad():
                    for k,v in model.state_dict().items():
                        v.copy_(torch.lerp(saved[k],proposal[k],scale) if v.is_floating_point() else saved[k])
                interrupt()
            with torch.no_grad():after=[nll(d) for d in hold]
            kl,shift=drift()
            reasons=assess_update(before,after,kl,shift)
            result["line_search_trials"]+=1
            if "nonfinite" in reasons:
                result.update(status="nonfinite_update",rejection_reasons=reasons)
                return result
            trial=dict(heldout_nll_after=after,ppo_anchor_kl=kl,critic_shift=shift,rejection_reasons=reasons)
            if scale==1.:
                result["full_proposal"]=dict(trial)
            result.update(trial)
            if not reasons:
                # A stop requested while evaluating the candidate still rolls
                # back to the exact original model before setting the commit flag.
                interrupt()
                if approve is not None and not approve(result):
                    result.update(status="duel_rejected",rejection_reasons=["independent_duel"])
                    return result
                interrupt()
                result.update(accepted=True,status="accepted",applied_scale=scale)
                break
        return result
    finally:
        if not result["accepted"]:model.load_state_dict(saved)
        step.zero_grad(set_to_none=True)
