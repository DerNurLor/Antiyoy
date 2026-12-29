"""Resource policies and batch boundaries, independent of the Java/PyTorch runtime."""

import json
import os
import secrets
import tempfile

CONTROL_FILE="resource-control.json"
CONTROL_DEFAULT=dict(workers=None,reserve_mib=None,inference_batch=None,revision="default")

def validate_control(value,stored=False):
    if not isinstance(value,dict):raise ValueError("Invalid resource settings")
    keys={"workers","reserve_mib","inference_batch"}|({"revision"} if stored else set())
    if set(value)!=keys:raise ValueError("Invalid resource settings fields")
    out={}
    for key,lo,hi in (("workers",1,16),("reserve_mib",512,16384),("inference_batch",1,64)):
        n=value[key]
        if n is not None and (type(n) is not int or not lo<=n<=hi):raise ValueError("Invalid resource setting: "+key)
        out[key]=n
    if stored:
        revision=value["revision"]
        if not isinstance(revision,str) or len(revision)>32 or not revision:raise ValueError("Invalid resource revision")
        out["revision"]=revision
    return out

def load_control(root):
    try:
        with (root/CONTROL_FILE).open("r",encoding="utf-8") as f:
            return validate_control(json.loads(f.read(4096)),stored=True)
    except FileNotFoundError:return dict(CONTROL_DEFAULT)

def save_control(root,value):
    result=validate_control(value)
    result["revision"]=secrets.token_hex(12)
    with tempfile.NamedTemporaryFile(mode="w",dir=root,prefix=".resources-",delete=False) as f:
        try:
            json.dump(result,f);f.write("\n");f.flush();os.fsync(f.fileno())
            os.replace(f.name,root/CONTROL_FILE)
        finally:
            if os.path.exists(f.name):os.unlink(f.name)
    return result

def logical_cpus():
    return len(os.sched_getaffinity(0)) if hasattr(os,"sched_getaffinity") else (os.cpu_count() or 2)

def worker_ceiling(cores,default):
    return min(16,max(1,cores,default))

def pool_action(workers,target,available,reserve,heap):
    """Only retire the highest idle slot. Never dispose an unfinished result."""
    if len(workers)>target:
        return "retire" if workers[-1].job is None else None
    if len(workers)<target and available>=reserve+heap+320:return "grow"
    return None

ROLLOUT_CHOICES=(4,8,16,24,32,48,64)

def worker_capacity(cores,available_mib,heap_mib,reserve_mib=1536,mode="balanced",cap=0):
    cpu=max(1,cores//2) if mode=="balanced" else max(1,cores)
    limit=cap or (6 if mode=="balanced" else 12)
    return max(1,min(16,limit,cpu,max(1,(available_mib-reserve_mib)//(heap_mib+320))))

def next_rollout(start,total,checkpoint,max_games):
    # Freeze actor for the whole packet. Only validation boundaries split it.
    if not 0<=start<total or checkpoint<=0 or max_games<=0:raise ValueError("Invalid rollout range")
    end=min(total,((start//checkpoint)+1)*checkpoint,start+max_games)
    return end-start

def opponent_slots(indices,pool_size):
    # Keep the original mixed-opponent schedule even when one packet spans
    # several 8-game blocks and multiple archived models.
    if pool_size<0:raise ValueError("Invalid opponent pool")
    return {i:(i//8)%(pool_size+1) for i in indices}

class MemoryGuard:
    """Hysteresis for admitting new matches, never kill running JVMs mid-game."""
    def __init__(self,workers,reserve):
        self.maximum=workers;self.limit=workers;self.reserve=reserve;self.last_raise=0.
    def reconfigure(self,workers,reserve):
        self.maximum=workers;self.reserve=reserve
        self.limit=min(self.limit,workers)
    def update(self,available,now,pressure="normal"):
        low=max(512,self.reserve//2)
        if pressure=="critical" or available<low:
            self.limit=1;self.last_raise=now
        elif pressure=="high" or available<self.reserve:
            self.limit=max(1,self.limit-1);self.last_raise=now
        elif available>self.reserve+512 and now-self.last_raise>=3:
            self.limit=min(self.maximum,self.limit+1);self.last_raise=now
        return self.limit

class MemoryPressure:
    """Linux PSI distinguishes active reclaim/thrashing from harmless occupied swap."""
    def __init__(self):
        self.previous=None
    def sample(self,now,proc=None):
        from pathlib import Path
        root=Path(proc or "/proc")
        values=dict(some_avg10=0.,full_avg10=0.,swap_fraction=0.,swap_io_mib_s=0.,level="normal")
        try:
            for line in (root/"pressure/memory").read_text().splitlines():
                parts=line.split()
                if parts[0] in ("some","full"):
                    values[parts[0]+"_avg10"]=max(0.,float(parts[1].split("=")[1]))
        except (OSError,ValueError,IndexError):pass
        try:
            mem={line.split(":")[0]:int(line.split()[1]) for line in (root/"meminfo").read_text().splitlines()}
            if mem.get("SwapTotal",0)>0:
                values["swap_fraction"]=max(0.,min(1.,1-mem["SwapFree"]/mem["SwapTotal"]))
        except (OSError,ValueError,KeyError,IndexError):pass
        try:
            stats=dict(line.split() for line in (root/"vmstat").read_text().splitlines())
            pages=int(stats["pswpin"])+int(stats["pswpout"])
            if self.previous and now>self.previous[0]:
                rate=max(0,pages-self.previous[1])*os.sysconf("SC_PAGE_SIZE")/1048576/(now-self.previous[0])
                values["swap_io_mib_s"]=round(rate,2)
            self.previous=(now,pages)
        except (OSError,ValueError,KeyError):pass
        if values["full_avg10"]>=3 or (values["swap_fraction"]>=.90 and values["swap_io_mib_s"]>=8):
            values["level"]="critical"
        elif values["some_avg10"]>=4 or values["full_avg10"]>=.75 or (values["swap_fraction"]>=.65 and values["swap_io_mib_s"]>=2):
            values["level"]="high"
        return values
