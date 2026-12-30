"""Deterministic fake workers: watchdog safety, full independent evaluation queues."""
import collections
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import sys
from unittest.mock import patch

HERE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(HERE))
spec=importlib.util.spec_from_file_location("parallel_trainer",HERE/"parallel-trainer.py")
mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)

def write(path,d):Path(path).write_text(json.dumps(d))

class FakeProcess:
    def __init__(self):self.code=None;self.killed=False
    def poll(self):return self.code
    def terminate(self):self.code=-15
    def wait(self,timeout=None):return self.code
    def kill(self):self.code=-9;self.killed=True
    def send_signal(self,sig):pass

def watchdog():
    with tempfile.TemporaryDirectory() as t:
        p=Path(t);w=object.__new__(mod.Worker);w.path=p;w.index=0;w.process=FakeProcess()
        w.job=None;w.stopped=False;w.paused_at=None;w.stall_seconds=300;w.restarts=0
        w.attempt=0;w.last_error=None;w.last_progress=0.;w.last_probe=0.;w.progress_key=None;w.progress_info=None
        clock=[100.]
        spawned=[]
        def spawn():
            assert w.process.poll() is not None
            w.process=FakeProcess();w.last_progress=clock[0];w.last_probe=0;w.progress_info=None;w.progress_key=None
            (p/"worker-progress.json").unlink(missing_ok=True)
            spawned.append(True)
        w.spawn=spawn
        job=dict(id="7",stage=1,index=9,actor="a",frozen="b",actor_id="a",frozen_id="b",policy_version=4,match_total=16)
        with patch.object(mod,"save",write),patch.object(mod.time,"monotonic",lambda:clock[0]):
            w.dispatch(job)
            write(p/"worker-progress.json",dict(job_id="7",phase="playing",loops=1,round=1,turns=1))
            clock[0]=200;w.health()
            assert w.progress_key==("playing",1,1,1)
            clock[0]=480;write(p/"worker-progress.json",dict(job_id="7",phase="playing",loops=20,round=1,turns=1));w.health()
            assert w.restarts==0,"A long round is not a stall if the engine progresses"
            w.pause();clock[0]=1000;w.health();w.resume();assert w.restarts==0
            (p/"7-family.bin").write_bytes(b"partial");(p/"6-family.bin").write_bytes(b"accepted")
            clock[0]=1301;w.health()
            assert len(spawned)==1 and w.restarts==1 and w.job==job
            assert json.loads((p/"request.json").read_text())==job
            assert not (p/"7-family.bin").exists() and (p/"6-family.bin").exists()
            # A second crash is retried once, a third fails safely.
            w.process.code=1;w.health();assert w.attempt==2
            w.process.code=1
            try:w.health()
            except RuntimeError as e:assert "retry limit" in str(e)
            else:raise AssertionError("Infinite restart")
            write(p/"result.json",dict(id="7",stage=1,actor_id="wrong",frozen_id="b",policy_version=4,invalid_actions=0))
            try:w.poll()
            except ValueError as e:assert "identity" in str(e)
            else:raise AssertionError("Bad policy result accepted")
    print("WATCHDOG PROGRESS, PAUSE, BOUNDED REPLAY AND IDENTITY PASS")

class EvalWorker:
    def __init__(self,index,history):self.index=index;self.job=None;self.history=history;self.ticks=0
    def dispatch(self,job):
        assert self.job is None;self.job=dict(job);self.history.append((self.index,job.copy()))
        self.ticks=6 if job["index"]==2 else 1
    def poll(self):
        if not self.job:return None
        self.ticks-=1
        if self.ticks:return None
        j=self.job;self.job=None
        m=dict(matches=1,mark=j["index"])
        return dict(index=j["index"],worker=self.index,stage=j["stage"],policy_version=j["policy_version"],eval_group=j["eval_group"],metrics=m,
                    decisions=1,spatial_decisions=1,executed_actions=1,invalid_actions=0,neural_end_turns=0,safety_stops=0)

def scheduler():
    with tempfile.TemporaryDirectory() as t:
        p=Path(t);a=p/"a";b=p/"b";f=p/"f"
        for i,path in enumerate((a,b,f)):path.write_bytes(bytes([i]))
        c=object.__new__(mod.Coordinator);c.run=p;c.settings=dict(maps=[1,4],factions=[2,4]);c.games=64;c.policy_version=2
        c.prefetch_indices=set();c.frozen=f;c.active_workers=1;c.max_workers=3;c.guard=SimpleNamespace(limit=3,reserve=1024,update=lambda *_:None)
        trace=[];c.workers=[EvalWorker(i,trace) for i in range(3)];c.digest=lambda x:hashlib.sha256(x.read_bytes()).hexdigest();c.inference=None
        c.serial=0;c.set_phase=lambda *_:None;c.telemetry=lambda *_:None;c.pause_if_needed=lambda:None
        c.pressure_probe=SimpleNamespace(sample=lambda *_:{"level":"normal"});c.memory_emergency=mod.resources.MemoryEmergency();c.emergency_armed=False;c.last_memory_check=0;c.available_memory=4096;c.n_results=c.completed_evals=c.peak_workers=0;c.totals=collections.Counter()
        c.metrics=SimpleNamespace(result=lambda *_:None);c.eval_history=[]
        merge=lambda rows:dict(matches=len(rows),indices=[r["mark"] for r in rows])
        # Mixed groups include same stage with different immutable actors.
        with patch.object(mod,"save",write),patch.object(mod,"merge_metrics",merge),patch.object(mod,"scenario_metrics",lambda r:[]),patch.object(mod,"memory_mib",lambda:4096):
            out=c.evaluate_many([(7,4,a,None),(7,4,b,None),(6,4,a,b)])
        assert len(out)==3 and all(m["indices"]==list(range(4)) for m in out)
        assert c.peak_workers==3 and c.active_workers==1 and c.completed_evals==12
        assert len({j["id"] for _,j in trace})==12
        assert len({(j["eval_group"],j["index"]) for _,j in trace})==12
        assert len({j["actor_id"] for _,j in trace if j["stage"]==7})==2
        assert all(g["collected"]==g["target"] for g in c.eval_groups)
        assert all(g["collected"]==4 for g in json.loads((p/"evaluation-batches.json").read_text())["groups"])
        assert [x["stage"] for x in c.eval_history]==[7,7,6]
        assert c.evaluation_cost(7,4)>c.evaluation_cost(7,0)
    print("MIXED EVALUATION GROUPS, COMPLETE COUNTS, PRIORITY AND IMMUTABLE ACTORS PASS")

class PoolWorker:
    def __init__(self,index,root,clock,ready=False):
        self.index=index;self.path=root/str(index);self.path.mkdir(exist_ok=True)
        for name in ("stop","ready.json"):(self.path/name).unlink(missing_ok=True)
        self.ready=ready;self.retiring_since=None;self.created=clock[0];self.process=FakeProcess()
        self.restarts=0;self.job=None;self.closed=False
    def close(self):
        assert self.job is None;self.closed=True

def live_resources():
    with tempfile.TemporaryDirectory() as t:
        root=Path(t);clock=[10.];memory=[8192]
        c=object.__new__(mod.Coordinator);c.root=root;c.args=SimpleNamespace(workers=0,resource_mode="intensive",ram_reserve_mib=1024,worker_heap="512m",inference_batch=0)
        c.control=dict(mod.resources.CONTROL_DEFAULT);c.max_workers=c.default_workers=c.active_workers=2;c.worker_ceiling=4
        c.pressure_probe=SimpleNamespace(sample=lambda *_:{"level":"normal"});c.memory_emergency=mod.resources.MemoryEmergency();c.emergency_armed=False;c.guard=mod.resources.MemoryGuard(2,1024);c.tune_levels=[1,2];c.tune_rates={};c.inference=None
        c.last_memory_check=0.;c.last_resource_check=0.;c.retry_resource_after=0.;c.retired_restarts=0;c.resource_error=None;c.peak_pool=2
        c.workers=[PoolWorker(i,root,clock,True) for i in range(2)]
        c.worker_factory=lambda i:PoolWorker(i,root,clock)
        def control(n):
            return mod.resources.save_control(root,dict(workers=n,reserve_mib=1024,inference_batch=None))
        def tick(t):clock[0]=t;c.resource_tick(force=True)
        with patch.object(mod,"memory_mib",lambda:memory[0]),patch.object(mod.time,"monotonic",lambda:clock[0]):
            cmd=control(4);tick(10)
            assert c.control==cmd and len(c.workers)==3 and not c.workers[-1].ready
            assert not c.can_dispatch(c.workers[-1])
            write(c.workers[-1].path/"ready.json",{"protocol":2});tick(14)
            assert len(c.workers)==4 and not c.workers[-1].ready
            write(c.workers[-1].path/"ready.json",{"protocol":2});tick(15)
            assert c.peak_pool==4 and all(w.ready for w in c.workers)
            tail=c.workers[-1];tail.job={"id":"last"};control(1);tick(16)
            assert c.admission_limit(True)==1 and not (tail.path/"stop").exists()
            assert tail.job=={"id":"last"} and not c.can_dispatch(c.workers[0],True)
            # Once the result is accepted, the file must survive reclamation.
            (tail.path/"42-family.bin").write_bytes(b"accepted");tail.job=None;tick(17)
            assert (tail.path/"stop").exists() and len(c.workers)==4
            tail.process.code=0;tick(18)
            assert tail.closed and (tail.path/"42-family.bin").read_bytes()==b"accepted"
            for a,b in ((19,20),(21,22)):
                w=c.workers[-1];tick(a);assert w.retiring_since is not None
                w.process.code=0;tick(b);assert w.closed
            assert len(c.workers)==1 and c.can_dispatch(c.workers[0],True)
            memory[0]=1400;control(4);tick(26)
            assert len(c.workers)==1 and c.resource_status()["waiting_for_ram"]
            memory[0]=8192;control(None);tick(30)
            assert c.max_workers==2 and len(c.workers)==2 and c.tune_levels
            # A failed new process is isolated; existing training worker remains.
            w=c.workers[-1];w.process.code=1;tick(31);tick(32)
            assert len(c.workers)==1 and c.resource_error and c.workers[0].ready
    print("LIVE POOL GROW, DRAIN, RAM GUARD, AUTO RESTORE AND FAILED SPAWN PASS")

def memory_protection():
    c=object.__new__(mod.Coordinator);c.max_workers=6
    c.guard=mod.resources.MemoryGuard(6,1536)
    c.memory_emergency=mod.resources.MemoryEmergency();c.emergency_armed=False
    c.last_memory_check=0.;c.available_memory=4096
    memory=[4096];pressure=["critical"];saved=[]
    c.pressure_probe=SimpleNamespace(sample=lambda *_:dict(level=pressure[0],full_avg10=3.5,swap_io_mib_s=12.))
    c.telemetry=lambda force:saved.append((force,c.pressure.copy()))
    with patch.object(mod,"memory_mib",lambda:memory[0]):
        # Exact regression: critical PSI persists far longer than the old
        # 8-second timer, but available RAM is healthy.
        for t in range(1,61):c.memory_tick(t)
        assert not saved and c.guard.limit==3 and not c.pressure["emergency"]["armed"]
        pressure[0]="normal"
        for t in range(61,74):c.memory_tick(t)
        assert c.guard.limit==6
        # Short low-memory episode does not stop and recovers.
        pressure[0]="critical";memory[0]=600
        for t in range(74,81):c.memory_tick(t)
        assert c.pressure["emergency"]["armed"] and c.guard.limit==1
        memory[0]=4096;c.memory_tick(81)
        assert not c.pressure["emergency"]["armed"] and not saved
        # Actual sustained pressure with low RAM triggers checkpoint-safe stop.
        memory[0]=600
        for t in range(82,94):c.memory_tick(t)
        try:c.memory_tick(94)
        except KeyboardInterrupt:pass
        else:raise AssertionError("Emergency did not stop safely")
        assert len(saved)==1 and saved[0][0] and saved[0][1]["emergency"]["stop_requested"]
    print("SUSTAINED PSI WITH HEALTHY RAM CONTINUES / LOW RAM RECOVERY / CONFIRMED EMERGENCY PASS")

if __name__=="__main__":watchdog();scheduler();live_resources();memory_protection()
