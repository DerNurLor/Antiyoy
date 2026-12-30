"""PPO lineages, verified champion transfer, curriculum and real-match Elo."""
import copy
from collections import deque
import json
from pathlib import Path
import benchmark
import autonomous_league as evolution

BRANCHES=benchmark.KINDS

def path(root,suite):
    if not benchmark.valid_id(suite):raise ValueError("Invalid league suite")
    return root/"leagues"/suite/"index.json"

def load(root,suite):
    p=path(root,suite)
    if not p.exists():return dict(id=suite,cycles=0,branches={},ratings={},last_run=None)
    d=json.loads(p.read_text())
    if d["id"]!=suite:raise ValueError("League suite mismatch")
    return d

def verified(root, entry, digest):
    if not entry:return None
    p=(root/entry["path"]).resolve()
    if not p.is_relative_to(root.resolve()) or not p.is_file():return None
    try:return p if digest(p)==entry["sha256"] else None
    except (OSError,ValueError):return None

def branch_score(v,branch):
    s=benchmark.scores(v)
    return s[branch] if branch=="overall" else s[branch]+.35*v["game"]+.15*v["survival"]

def adapt(base,branch,metrics,index):
    p=copy.deepcopy(base);p["name"]="custom";p["opponents"]="mixed"
    changes={}
    boosts={
        "economy":(("reward","farms",1.20),("reward","economy",1.20),("events","bankruptcy",1.15),("events","starvation",1.15),("events","farm_loss",1.12),("events","farm_build",.90)),
        "defense":(("reward","defense",1.25),("events","farm_protect",1.15),("events","capital_protect",1.20),("events","territory_loss",1.15),("events","tower_build",.90),("events","fort_build",.90)),
        "war":(("reward","military",1.20),("reward","victory",1.15),("events","enemy_capture",1.12),("events","enemy_unit",1.15),("events","unit_loss",1.10)),
        "overall":(("reward","victory",1.12),("reward","territory",1.12),("events","capital_loss",1.10)),
    }
    # All lineages control reckless recruitment; user-disabled events remain zero.
    boosts["sustainability"]=(("events","starvation",1.30),("events","recruit",.80),
                             ("events","bankruptcy",1.12),("events","farm_protect",1.10))
    groups=[branch]
    if metrics and index:
        deficits={k:(index["high_water"][k]-tol-metrics[k])/tol for k,tol in benchmark.TOLERANCE.items() if k in index["high_water"] and k in metrics}
        if deficits and max(deficits.values())>0:
            weakest=max(deficits,key=deficits.get)
            extra={"game":"war","quality":"economy","survival":"defense","farms":"economy","defense":"defense","economy":"economy"}[weakest]
            groups.append(extra)
    for group in ["sustainability"]+list(dict.fromkeys(groups)):
        for section,key,mult in boosts[group]:
            old=base[section][key]
            p[section][key]=round(min(10,old*1.35,max(old*.75,p[section][key]*mult)),5)
            if p[section][key]!=old:changes[section+"."+key]={"base":old,"effective":p[section][key]}
    return p,changes,groups

def entry(root,p,digest,metrics=None,optimizer=None):
    e=dict(path=str(p.relative_to(root)),sha256=digest(p),metrics=metrics)
    if optimizer and optimizer.is_file():e["optimizer"]=str(optimizer.relative_to(root))
    return e

def champion_seed(root,records,branches,digest):
    """Use a measured current champion, never an old record for different weights."""
    candidate=entry(root,root/"champion.bin",digest)
    sha=candidate["sha256"]
    # Prefer the exact current champion's most recent measured overall record.
    ranked=[records.get("overall")]+[r for r in records.values()]
    ranked += [b.get(k) for b in branches.values() for k in ("head","best")]
    for item in ranked:
        if item and item.get("sha256")==sha and item.get("metrics"):
            candidate["metrics"]=item["metrics"]
            break
    try:
        marker=json.loads((root/"torch-optimizer.json").read_text())
        if marker.get("model_sha256")==sha and (root/"torch-optimizer.pt").is_file():
            candidate["optimizer"]="torch-optimizer.pt"
    except (OSError,ValueError,AttributeError):pass
    return candidate

def transfer_seed(branch,head,champion):
    """Conservative, once-per-donor warm start. Never replace unmeasured recovery data."""
    if not head or not head.get("metrics") or not champion.get("metrics"):return None
    if head["sha256"]==champion["sha256"] or branch.get("last_transfer_sha256")==champion["sha256"]:return None
    a,b=head["metrics"],champion["metrics"]
    if b["game"]-a["game"]<.14-1e-9 or b.get("wins",0)-a.get("wins",0)<.10-1e-9:return None
    if b["survival"]<a["survival"]-.05:return None
    return dict(from_sha256=head["sha256"],to_sha256=champion["sha256"],
                game_before=a["game"],game_donor=b["game"],reason="lagging_branch")

def plan(root,suite,base,index,digest,shortlist,games,rivals=()):
    if base["opponents"]=="autonomous":return evolution.plan(root,suite,base,index,digest,shortlist,games,rivals)
    d=load(root,suite);branch=BRANCHES[d["cycles"]%len(BRANCHES)]
    b=d["branches"].get(branch,{})
    seed=b.get("head")
    if seed and not verified(root,seed,digest):raise ValueError("League branch checkpoint missing or corrupt: "+branch)
    records=(index or {}).get("records",{})
    def archived(rec):
        return dict(path=f'benchmarks/{suite}/models/{rec["sha256"]}.bin',sha256=rec["sha256"],metrics=rec["metrics"])
    if not seed:
        rec=records.get(branch) if branch!="overall" else None
        if rec and verified(root,archived(rec),digest):seed=archived(rec)
        else:
            p=root/("working-policy.bin" if branch=="overall" else "champion.bin")
            seed=entry(root,p,digest,optimizer=root/"torch-optimizer.pt" if branch=="overall" else None)
    champion=champion_seed(root,records,d["branches"],digest)
    previous=seed
    transfer=transfer_seed(b,b.get("head"),champion)
    if transfer:seed=champion
    # Historical war candidates are useful curriculum opponents even when rejected
    # by the universal champion gate. Rank by measured war score, not Elo alone.
    try:
        with (root/"history.jsonl").open(encoding="utf-8") as f:lines=deque(f,maxlen=500)
    except FileNotFoundError:lines=[]
    wars=[]
    if records.get("war"):wars.append(archived(records["war"]))
    for key in ("best","head"):
        e=d["branches"].get("war",{}).get(key)
        if e and e.get("metrics"):wars.append(e)
    completed=[]
    for line in reversed(lines):
        try:
            row=json.loads(line);run=row.get("run")
            if row.get("event")!="completed" or not isinstance(run,str) or Path(run).name!=run or run in (".",".."):continue
            if row.get("promoted") is True:
                completed.append(dict(path=f"runs/{run}/neural-policy.bin",sha256=row["candidate_sha256"]))
            if row.get("league_branch")=="war" and row.get("benchmark_id")==suite and row.get("fixed_candidate"):
                wars.append(archived(dict(sha256=row["candidate_sha256"],metrics=row["fixed_candidate"])))
        except (ValueError,KeyError,AttributeError):continue
    war=None
    for e in sorted(wars,key=lambda x:benchmark.scores(x["metrics"])["war"],reverse=True):
        if e["sha256"]!=champion["sha256"] and e["sha256"]!=seed["sha256"] and verified(root,e,digest):
            war=e;break
    if not war and records.get("war",{}).get("sha256")==champion["sha256"]:
        war=champion
    pool=[];seen=set()
    # Actual files are snapshotted in the run before workers start.
    candidates=[champion]
    external=list(rivals)
    if external:
        offset=d["cycles"]%len(external)
        external=external[offset:]+external[:offset]
    # One cross-architecture rival per cycle is guaranteed when available.
    candidates += external[:1]
    if war and war["sha256"] not in {e["sha256"] for e in candidates}:candidates.append(war)
    # Retain the replaced branch as an opponent when a slot is available.
    if transfer and len({e["sha256"] for e in candidates})<3 and previous["sha256"] not in {e["sha256"] for e in candidates}:
        candidates.append(previous)
    pinned=len(candidates)
    order=BRANCHES[d["cycles"]%4:]+BRANCHES[:d["cycles"]%4]
    candidates += [archived(records[k]) for k in order if k in records]
    candidates += [v["best"] for v in d["branches"].values() if v.get("best")]
    # Rotate recent verified historical champions into the league when specialists overlap.
    candidates += completed
    # Incumbent always present; rotate the remaining models across cycles.
    candidates += external[1:]
    if len(candidates)>pinned:
        rest=candidates[pinned:];offset=d["cycles"]%len(rest)
        candidates=candidates[:pinned]+rest[offset:]+rest[:offset]
    for e in candidates:
        if e["sha256"] not in seen and verified(root,e,digest):
            pool.append(e);seen.add(e["sha256"])
        if len(pool)==3:break
    p,changes,focus=adapt(base,branch,seed.get("metrics") or b.get("last_metrics"),index)
    war_sha=war["sha256"] if war and war["sha256"] in seen else None
    return p,dict(branch=branch,seed=copy.deepcopy(seed),pool=copy.deepcopy(pool),changes=changes,focus=focus,shortlist=shortlist,games=games,
                  transfer=transfer,war_opponent=war_sha,random_baseline=d["cycles"]%4==0)

def branch_state(d,config):
    branches=evolution.state(d)["branches"] if evolution.enabled(config) else d["branches"]
    return branches.setdefault(config["branch"],{"attempts":0,"stale":0,"decline":0})

def finish(root,meta,report,details,run,digest):
    if evolution.enabled(meta["league"]):return evolution.finish(root,meta,report,details,run,digest)
    config=meta["league"];d=load(root,meta["benchmark_id"])
    if d["last_run"]==run.name:return d,d["last_result"]
    branch=config["branch"]
    if branch!=BRANCHES[d["cycles"]%4]:raise ValueError("League cycle ordering mismatch")
    b=d["branches"].setdefault(branch,{"attempts":0,"stale":0,"decline":0})
    c=entry(root,run/"neural-policy.bin",digest,details["fixed_candidate"],run/"selected-optimizer.pt")
    if not b.get("best") and config["seed"].get("metrics"):b["best"]=config["seed"]
    best=b.get("best");v=c["metrics"]
    improved=not best or branch_score(v,branch)>branch_score(best["metrics"],branch)+.005
    b["head"]=c;b["attempts"]+=1
    b["stale"]=0 if improved else b["stale"]+1
    severe=best and (v["game"]<best["metrics"]["game"]-.18 or v["survival"]<best["metrics"]["survival"]-.18)
    b["decline"]=b["decline"]+1 if severe else 0
    if improved:b["best"]=c
    rollback=b["stale"]>=6 or b["decline"]>=2
    if rollback:b["head"]=b["best"];b["stale"]=b["decline"]=0
    matches=report["league_matches"]
    rate_matches(d,config,c["sha256"],matches)
    if config.get("transfer"):
        b["last_transfer_sha256"]=config["transfer"]["to_sha256"]
        b["transfers"]=b.get("transfers",0)+1
    b["last_metrics"]=v;d["cycles"]+=1;d["last_run"]=run.name
    result=dict(league_branch=branch,league_rollback=rollback,league_improved=improved,league_head_sha256=b["head"]["sha256"],league_matches=matches,league_shortlist=report["league_shortlist"],league_transfer=config.get("transfer"),
                league_war_opponent=config.get("war_opponent"))
    d["last_result"]=result
    return d,result

def rate_matches(d,config,sha,matches):
    expected=[e["sha256"] for e in config["pool"] if e["sha256"]!=sha]
    if [m["opponent"] for m in matches]!=expected:raise ValueError("League opponents mismatch")
    def rating(s):return d["ratings"].setdefault(s,dict(elo=1500.,games=0,wins=0,losses=0,ties=0))
    rating(sha)
    for m in matches:
        a=rating(sha);o=rating(m["opponent"]);n=config["games"]
        w,l,t=(m[k] for k in ("wins","losses","ties"))
        if any(type(x) is not int or x<0 for x in (w,l,t)) or w+l+t!=n:raise ValueError("League result mismatch")
        delta=16*(w+.5*t-n/(1+10**max(-10,min(10,(o["elo"]-a["elo"])/400))))
        for r,sign,win,loss in ((a,1,w,l),(o,-1,l,w)):
            r["elo"]+=sign*delta;r["games"]+=n;r["wins"]+=win;r["losses"]+=loss;r["ties"]+=t
