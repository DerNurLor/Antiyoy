"""Persistent, validated training profile. Browser changes take effect at the next cycle."""
import copy
import json
import math
import os
import tempfile

REWARDS = ("territory", "farms", "economy", "defense", "military", "combat", "victory", "farm_target")
WEIGHTS = {
    "balanced": (2.4,1.6,1.5,1.7,.8,1.7,3,.18),
    "economy": (1.5,3.0,2.7,1.3,.6,1.2,3,.24),
    "defense": (1.6,1.8,1.8,3.2,1.1,1.6,3,.20),
    "war": (2.0,1.5,1.6,1.5,1.8,3.2,4,.18),
}
def preset(name="balanced"):
    return dict(name=name, rules="classic", diplomacy=False, fog=False, maps=[1,2,4], factions=[2,4,6],
                opponents="mixed", teacher_games=8, games=192, rounds=96, validation=24, test=48,
                reward=dict(zip(REWARDS, WEIGHTS[name])))

def validate(p):
    def require(ok, label):
        if not ok: raise ValueError("Invalid training profile: "+label)
    require(isinstance(p,dict) and set(p)==set(preset()),"fields")
    require(p["name"] in (*WEIGHTS,"custom"),"name")
    require(p["rules"] in ("classic","extended","mixed"),"rules")
    require(type(p["diplomacy"]) is bool and type(p["fog"]) is bool,"diplomacy/fog")
    require(p["opponents"] in ("mixed","self-play","grandmaster"),"opponents")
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
