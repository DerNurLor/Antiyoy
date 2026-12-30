"""Outcome-driven PPO population, isolated from the hand-shaped league.
Behavior measurements describe discovered policies; they never reward actions.
"""
import copy
import math
import benchmark

BRANCHES=("auto-1","auto-2","auto-3","auto-4")
EXPLORATION=(.012,.018,.024,.036)
ARCHIVE_LIMIT=12
FLOORS={"game":.07,"wins":.08,"actual_win_rate":.05}
STYLE=("farms","defense","army","economy")

def state(d):
    return d.setdefault("autonomous",dict(cycles=0,branches={},archive=[]))

def enabled(config):
    return bool(config and config.get("mode")=="autonomous")

def metrics(raw,n):
    v=benchmark.summary(raw,n)
    wins=raw["actual_wins"];finishes=raw["actual_finishes"]
    if type(wins) is not int or type(finishes) is not int or not 0<=wins<=min(finishes,raw["wins_by_territory"]) or finishes>n:
        raise ValueError("Invalid completed-match counts")
    v["actual_win_rate"]=wins/n
    return v

def strength(v):
    # Outcome-only selection. Territory is a useful signal in capped games.
    return .6*v["wins"]+.25*v["game"]+.15*v.get("actual_win_rate",0.)

def descriptor(v):
    return [max(0.,min(1.,v[k])) for k in STYLE]

def distance(a,b):
    return math.sqrt(sum((x-y)**2 for x,y in zip(a,b))/len(STYLE))

def novelty(v,archive):
    x=descriptor(v)
    return min((distance(x,descriptor(e["metrics"])) for e in archive),default=1.)

def update_archive(archive,candidate,reference):
    """Keep distinct competitive strategies; never retain weakness for novelty alone."""
    v=candidate["metrics"]
    peak=max([strength(reference)]+[strength(e["metrics"]) for e in archive])
    floor=max(strength(reference)-.12,peak-.16)
    result=[e for e in archive if strength(e["metrics"])>=floor and e["sha256"]!=candidate["sha256"]]
    if strength(v)<floor:return result
    if result:
        neighbor=min(result,key=lambda e:distance(descriptor(v),descriptor(e["metrics"])))
        if distance(descriptor(v),descriptor(neighbor["metrics"]))<.08:
            if strength(v)<=strength(neighbor["metrics"]):return result
            result.remove(neighbor)
    result.append(candidate)
    if len(result)>ARCHIVE_LIMIT:
        remaining=sorted(result,key=lambda e:(strength(e["metrics"]),e["sha256"]),reverse=True)
        result=[remaining.pop(0)]
        while remaining and len(result)<ARCHIVE_LIMIT:
            best=max(remaining,key=lambda e:(novelty(e["metrics"],result),strength(e["metrics"]),e["sha256"]))
            result.append(best);remaining.remove(best)
    return result

def historical_slots(indices,pool_size):
    # Quarter pure self-play, quarter recent frozen, half immutable history.
    if pool_size<1:raise ValueError("Autonomous population has no verified opponent")
    return {k:((k//4*2+(k+k//4)%4-2)%pool_size)+1 for k in indices if (k+k//4)%4>=2}

def plan(root,suite,base,index,digest,shortlist,games,rivals=()):
    import neural_league as league
    d=league.load(root,suite);a=state(d);i=a["cycles"];branch=BRANCHES[i%4]
    b=a["branches"].get(branch,{})
    records=(index or {}).get("records",{})
    champion=league.champion_seed(root,records,d["branches"],digest)
    seed=b.get("head")
    if seed and not league.verified(root,seed,digest):raise ValueError("Invalid autonomous checkpoint: "+branch)
    if not seed:
        # The first lineage preserves the current working policy; others start
        # from the existing champion rather than randomizing the trained model.
        seed=league.entry(root,root/"working-policy.bin",digest,optimizer=root/"torch-optimizer.pt") if i==0 else champion
    archive=[e for e in a["archive"] if league.verified(root,e,digest)]
    historical=archive+[b[k] for b in a["branches"].values() for k in ("best","head") if b.get(k)]
    historical+=[dict(path=f'benchmarks/{suite}/models/{r["sha256"]}.bin',sha256=r["sha256"],metrics=r["metrics"]) for r in records.values()]
    historical+=list(rivals)
    if historical:
        offset=i%len(historical);historical=historical[offset:]+historical[:offset]
    pool=[];seen=set()
    for e in [champion]+historical:
        if e["sha256"] not in seen and league.verified(root,e,digest):
            pool.append(e);seen.add(e["sha256"])
        if len(pool)==4:break
    return copy.deepcopy(base),dict(mode="autonomous",branch=branch,seed=copy.deepcopy(seed),pool=copy.deepcopy(pool),
        changes={},focus=["autonomous"],entropy=EXPLORATION[i%4],archive=[{"sha256":e["sha256"],"metrics":e["metrics"]} for e in archive],
        shortlist=shortlist,games=games,transfer=None,war_opponent=None,random_baseline=i%4==0)

def evaluate(report,index,suite,candidate_sha,reference_sha,run,fresh_ok,experiment,archive_expected):
    # Retain ordinary benchmark statistics and diagnostic records, but don't
    # require particular farm/fortification/economy values for admission.
    _,index,details=benchmark.evaluate(report,index,suite,candidate_sha,reference_sha,run,False,experiment,archive_expected)
    n=int(suite.split("-p")[1].split("-r")[0])
    c=metrics(report["fixed_candidate"],n);r=metrics(report["fixed_reference"],n)
    water=index.setdefault("autonomous_high_water",{})
    for k in FLOORS:water[k]=max(water.get(k,-math.inf),r[k])
    for item in report.get("fixed_archive",[]):
        v=metrics(item["metrics"],n)
        if strength(v)>=strength(r)-.08:
            for k in FLOORS:water[k]=max(water[k],v[k])
    floors={k:water[k]-tol for k,tol in FLOORS.items()}
    checks={k:c[k]>=v-1e-9 for k,v in floors.items()}
    checks["strength"]=strength(c)>=strength(r)-.05
    passed=fresh_ok and all(checks.values()) and not experiment
    if passed:
        for k in FLOORS:water[k]=max(water[k],c[k])
        benchmark.raise_water(index,c)
        benchmark.update_record(index,"overall",c,candidate_sha,run,"candidate")
    details.update(fixed_candidate=c,fixed_reference=r,fixed_floors=floors,fixed_gate=checks,fixed_pass=all(checks.values()),candidate_passed=passed)
    return passed,index,details

def finish(root,meta,report,details,run,digest):
    import neural_league as league
    config=meta["league"];d=league.load(root,meta["benchmark_id"]);a=state(d)
    if d["last_run"]==run.name:return d,d["last_result"]
    branch=config["branch"]
    if branch!=BRANCHES[a["cycles"]%4]:raise ValueError("Autonomous cycle ordering mismatch")
    b=a["branches"].setdefault(branch,dict(attempts=0,stale=0,decline=0))
    c=league.entry(root,run/"neural-policy.bin",digest,details["fixed_candidate"],run/"selected-optimizer.pt")
    if not b.get("best") and config["seed"].get("metrics") and "actual_win_rate" in config["seed"]["metrics"]:b["best"]=config["seed"]
    v=c["metrics"];best=b.get("best")
    improved=not best or strength(v)>strength(best["metrics"])+.005
    b["head"]=c;b["attempts"]+=1;b["stale"]=0 if improved else b["stale"]+1
    b["decline"]=b["decline"]+1 if best and strength(v)<strength(best["metrics"])-.18 else 0
    if improved:b["best"]=c
    rollback=b["stale"]>=6 or b["decline"]>=2
    if rollback:b["head"]=b["best"];b["stale"]=b["decline"]=0
    b["last_metrics"]=v
    archived=dict(c,path=f'benchmarks/{meta["benchmark_id"]}/models/{c["sha256"]}.bin')
    archived.pop("optimizer",None)
    if not league.verified(root,archived,digest):raise ValueError("Missing archived candidate")
    a["archive"]=update_archive(a["archive"],archived,details["fixed_reference"])
    league.rate_matches(d,config,c["sha256"],report["league_matches"])
    a["cycles"]+=1;d["last_run"]=run.name
    result=dict(league_branch=branch,league_rollback=rollback,league_improved=improved,
        league_head_sha256=b["head"]["sha256"],league_matches=report["league_matches"],league_shortlist=report["league_shortlist"],
        evolution=dict(mode="autonomous",branch=branch,entropy=config["entropy"],strength=strength(v),
                       novelty=novelty(v,config["archive"]),population=len(a["branches"]),archive_size=len(a["archive"])))
    d["last_result"]=result
    return d,result
