"""Stable classical benchmark and non-regressing champion selection, independent of IO."""
import copy
import math
import re

KINDS=("overall","economy","defense","war")
# Absolute tolerances on a fixed, versioned suite; never relative to the most recent dip.
TOLERANCE={"game":.07,"quality":.035,"survival":.08,"farms":.025,"defense":.07,"economy":.10}

def suite_id(games, rounds):
    if type(games) is not int or games<8 or games>256 or games%2 or type(rounds) is not int or not 1<=rounds<=600:
        raise ValueError("Invalid benchmark size")
    return f"classic-v1-p{games}-r{rounds}"

def valid_id(value):
    return isinstance(value,str) and re.fullmatch(r"classic-v1-p[0-9]+-r[0-9]+",value) is not None

def summary(m, games):
    if m["matches"]!=games or m["wins_by_territory"]+m["opponent_wins"]+m["ties"]!=games or m["model_seats"]<=0 or m["model_seats"]!=m["baseline_seats"]:
        raise ValueError("Invalid fixed benchmark metrics")
    survivors=m["model_survivors"]
    if not 0<=survivors<=m["model_seats"]:raise ValueError("Invalid survivor count")
    result={
        "wins":m["wins_by_territory"]/games,
        "territory":m["model_mean_territory"],
        "game":m["wins_by_territory"]/games+m["model_mean_territory"]-m["baseline_mean_territory"],
        "quality":m["model_mean_quality"],
        "survival":survivors/m["model_seats"],
        "farms":m["model_mean_farm_density"],
        "defense":m["model_mean_fortified_border"],
        "economy":m["model_mean_economy"],
        "army":m["model_mean_army_ready"],
        "profit":m["model_mean_profit"],
        "survivor_quality":m["model_survivor_mean_quality"],
        "survivor_farms":m["model_survivor_mean_farm_density"],
        "survivor_defense":m["model_survivor_mean_fortified_border"],
        "survivor_economy":m["model_survivor_mean_economy"],
        "survivor_army":m["model_survivor_mean_army_ready"],
        "survivor_profit":m["model_survivor_mean_profit"],
        "survivors":survivors,"seats":m["model_seats"],
    }
    for k,v in result.items():
        if v is None and k.startswith("survivor_"):continue
        if type(v) not in (int,float) or not math.isfinite(v):raise ValueError("Invalid benchmark value: "+k)
    for k in ("wins","territory","survival","farms","defense","army"):
        if not 0<=result[k]<=1:raise ValueError("Benchmark fraction out of range: "+k)
    return result

def scores(v):
    return {"overall":v["game"]+.65*v["quality"]+.20*v["survival"],
            "economy":.65*v["economy"]+.35*min(1,v["farms"]/.18),
            "defense":.8*v["defense"]+.2*v["survival"],
            "war":v["game"]+.2*v["army"]}

def update_record(index, kind, v, sha, run, origin, experiment=False):
    score=scores(v)[kind]
    old=index["records"].get(kind)
    if old is None or score>old["score"]+1e-8:
        index["records"][kind]={"score":score,"sha256":sha,"run":run,"origin":origin,"experiment":experiment,"metrics":v}

def raise_water(index, v):
    for k in TOLERANCE:index["high_water"][k]=max(index["high_water"].get(k,-math.inf),v[k])

def evaluate(report, index, suite, candidate_sha, reference_sha, run, fresh_ok, experiment, archive_expected):
    games=int(suite.split("-p")[1].split("-r")[0])
    if report.get("benchmark_id")!=suite or not valid_id(suite):raise ValueError("Fixed benchmark identifier mismatch")
    c=summary(report["fixed_candidate"],games);r=summary(report["fixed_reference"],games)
    index=copy.deepcopy(index) if index is not None else {"id":suite,"high_water":{},"records":{}}
    if index.get("id")!=suite:raise ValueError("Incorrect benchmark history")
    # The incumbent is an admitted model. Its exact re-test establishes the initial anchor.
    raise_water(index,r)
    for kind in KINDS:update_record(index,kind,r,reference_sha,run,"incumbent")
    archived=report.get("fixed_archive",[])
    if [a["sha256"] for a in archived]!=list(archive_expected):raise ValueError("Historical checkpoint list mismatch")
    for item in archived:
        a=summary(item["metrics"],games);sha=item["sha256"]
        # Historical champions are re-tested, not compared using obsolete reports. An economically
        # strong but militarily noncompetitive archive cannot impose impossible global floors.
        if a["game"]>=r["game"]-.08 and a["survival"]>=r["survival"]-.08:
            for kind in KINDS:update_record(index,kind,a,sha,run,"historical")
            if a["quality"]>=r["quality"]-.035:raise_water(index,a)
    floors={k:index["high_water"][k]-tol for k,tol in TOLERANCE.items()}
    checks={k:c[k]>=v-1e-9 for k,v in floors.items()}
    checks["overall"]=scores(c)["overall"]>=scores(r)["overall"]-.035
    stable=all(checks.values())
    passed=fresh_ok and stable
    # Specialist rankings may learn from rejected/experimental models, but only viable ones.
    if c["game"]>=index["high_water"]["game"]-.10 and c["survival"]>=index["high_water"]["survival"]-.08:
        for kind in ("economy","defense","war"):update_record(index,kind,c,candidate_sha,run,"candidate",experiment)
    if passed and not experiment:
        raise_water(index,c)
        update_record(index,"overall",c,candidate_sha,run,"candidate")
    return passed, index, {"benchmark_id":suite,"fixed_candidate":c,"fixed_reference":r,
                          "fixed_floors":floors,"fixed_gate":checks,"fixed_pass":stable,
                          "candidate_passed":passed,"experiment":experiment,
                          "historical_retested":len(archived)}

def experiment_profile(base,index,cycle):
    """Adjust a copy only, never the saved user's profile. One focused change per experiment."""
    p=copy.deepcopy(base)
    v=(index or {}).get("records",{}).get("overall",{}).get("metrics")
    focus=min(("economy","defense","war"),key=lambda k:{"economy":min(1,v["farms"]/.18),"defense":min(1,v["defense"]/.25),"war":min(1,v["army"]/.30)}[k]) if v else ("economy","defense","war")[(cycle//4-1)%3]
    p["name"]="custom"
    def increase(group,key,factor):
        p[group][key]=round(min(10,max(.005,p[group][key]*factor)),5)
    if focus=="economy":
        for key in ("farms","economy"):increase("reward",key,1.15)
        for key in ("farm_loss","bankruptcy","starvation"):increase("events",key,1.10)
        p["events"]["farm_build"]=round(p["events"]["farm_build"]*.85,5)
    elif focus=="defense":
        increase("reward","defense",1.20)
        for key in ("farm_protect","capital_protect","territory_loss"):increase("events",key,1.08)
        for key in ("tower_build","fort_build"):p["events"][key]=round(p["events"][key]*.85,5)
    else:
        for key in ("military","victory"):increase("reward",key,1.12)
        for key in ("enemy_capture","enemy_unit"):increase("events",key,1.10)
    p["opponents"]="mixed"
    return p,focus
