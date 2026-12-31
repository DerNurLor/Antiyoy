"""Persistent, validated training profile. Browser changes take effect at the next cycle."""
import copy
import json
import math
import os
import tempfile

REWARDS = ("territory", "farms", "economy", "defense", "military", "combat", "victory", "farm_target")
EVENT_DEFAULTS = {
    "neutral_capture":.035, "enemy_capture":.10, "territory_loss":.14,
    "farm_build":.10, "tower_build":.12, "fort_build":.19, "fort_upgrade":.10,
    "farm_loss":.24, "tower_loss":.28, "fort_loss":.42, "capital_loss":.55,
    "enemy_farm":.12, "enemy_tower":.14, "enemy_fort":.22, "enemy_capital":.30,
    "recruit":.015, "unit_loss":.07, "enemy_unit":.12, "starvation":.11, "bankruptcy":.35,
    "tree_clear":.025, "farm_protect":.06, "tower_protect":.07, "fort_protect":.09, "capital_protect":.08,
    "province_merge":.09, "province_split":.13, "transfer_in":.025, "transfer_out":.035,
}
NEGATIVE_EVENTS={"territory_loss","farm_loss","tower_loss","fort_loss","capital_loss","unit_loss","starvation","bankruptcy","province_split","transfer_out"}

def event_preset(name):
    if name=="autonomous":return dict.fromkeys(EVENT_DEFAULTS,0.)
    values=EVENT_DEFAULTS.copy()
    if name=="economy":
        for key in ("farm_build","farm_protect","farm_loss","tree_clear","bankruptcy"):values[key]*=1.6
    if name=="defense":
        for key in ("tower_build","fort_build","fort_upgrade","tower_protect","fort_protect","capital_protect","farm_protect","territory_loss","tower_loss","fort_loss","capital_loss"):values[key]*=1.6
    if name=="war":
        for key in ("enemy_capture","enemy_unit","enemy_farm","enemy_tower","enemy_fort","enemy_capital","unit_loss","recruit"):values[key]*=1.6
    return {k:round(v,5) for k,v in values.items()}

WEIGHTS = {
    "balanced": (2.4,1.6,1.5,1.7,.8,1.7,3,.18),
    "economy": (1.5,3.0,2.7,1.3,.6,1.2,3,.24),
    "defense": (1.6,1.8,1.8,3.2,1.1,1.6,3,.20),
    "war": (2.0,1.5,1.6,1.5,1.8,3.2,4,.18),
    "autonomous": (.6,0,0,0,0,0,4,.18),
}
def preset(name="balanced"):
    return dict(name=name, rules="classic", diplomacy=False, fog=False, maps=[1,2,4], factions=[2,4,6],
                opponents="autonomous" if name=="autonomous" else "mixed", auto_experiments=False, search_distill=name=="autonomous", teacher_games=0 if name=="autonomous" else 8, games=192, rounds=96, validation=24, test=48,
                reward=dict(zip(REWARDS, WEIGHTS[name])),events=event_preset(name))

def validate(p):
    def require(ok, label):
        if not ok: raise ValueError("Invalid training profile: "+label)
    require(isinstance(p,dict),"fields")
    p=copy.deepcopy(p)
    # Old saved profiles keep all their customized values and gain event defaults.
    if "events" not in p:p["events"]=event_preset(p.get("name","balanced"))
    if "auto_experiments" not in p:p["auto_experiments"]=False
    if "search_distill" not in p:p["search_distill"]=p.get("opponents")=="autonomous"
    require(set(p)==set(preset()),"fields")
    require(p["name"] in (*WEIGHTS,"custom"),"name")
    require(p["rules"] in ("classic","extended","mixed"),"rules")
    require(type(p["diplomacy"]) is bool and type(p["fog"]) is bool,"diplomacy/fog")
    require(not p["diplomacy"],"Fully learned policy: diplomacy must be disabled")
    require(p["opponents"] in ("mixed","self-play","grandmaster","autonomous"),"opponents")
    require(type(p["auto_experiments"]) is bool,"auto_experiments")
    require(type(p["search_distill"]) is bool,"search_distill")
    for key, allowed in (("maps",[1,2,4,9,16,36,64]),("factions",list(range(2,7)))):
        v=p[key]
        require(isinstance(v,list) and bool(v) and all(type(x) is int and x in allowed for x in v),key)
        require(len(set(v))==len(v),key)
    for k,lo,hi,step in (("teacher_games",0,96,4),("games",8,10000,4),("rounds",1,600,1),("validation",8,10000,2),("test",8,10000,2)):
        v=p[k]
        require(type(v) is int and lo<=v<=hi and v%step==0,k)
    r=p["reward"]
    require(isinstance(r,dict) and set(r)==set(REWARDS),"reward fields")
    for k,v in r.items():
        require(type(v) in (float,int) and math.isfinite(v) and (.05<=v<=.5 if k=="farm_target" else 0<=v<=10),k)
    require(r["victory"]>0,"victory must be positive")
    e=p["events"]
    require(isinstance(e,dict) and set(e)==set(EVENT_DEFAULTS),"event fields")
    for k,v in e.items():require(type(v) in (float,int) and math.isfinite(v) and 0<=v<=10,k)
    if p["opponents"]=="autonomous":
        canonical=preset("autonomous")
        require(p["name"]=="autonomous","autonomous profile name")
        require(p["teacher_games"]==0 and not p["auto_experiments"],"autonomous mode disables teacher and reward experiments")
        require(r==canonical["reward"] and e==canonical["events"],"autonomous mode uses outcome rewards only")
    else:require(p["name"]!="autonomous","autonomous profile requires autonomous opponents")
    return copy.deepcopy(p)

def load(root):
    path=root/"training-profile.json"
    if not path.exists(): return preset()
    return validate(json.loads(path.read_text()))

def save(root,p):
    p=validate(p)
    with tempfile.NamedTemporaryFile(mode="w",dir=root,prefix=".profile-",delete=False) as f:
        try:
            json.dump(p,f,indent=2);f.write("\n");f.flush();os.fsync(f.fileno())
            os.replace(f.name,root/"training-profile.json")
        finally:
            if os.path.exists(f.name):os.unlink(f.name)
    return p
