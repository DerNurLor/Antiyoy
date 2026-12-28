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
        c.prefetch_indices=set();c.frozen=f;c.active_workers=1;c.max_workers=3;c.guard=SimpleNamespace(limit=3,update=lambda *_:None)
        trace=[];c.workers=[EvalWorker(i,trace) for i in range(3)];c.digest=lambda x:hashlib.sha256(x.read_bytes()).hexdigest();c.inference=None
        c.serial=0;c.set_phase=lambda *_:None;c.telemetry=lambda *_:None;c.pause_if_needed=lambda:None
        c.last_memory_check=0;c.available_memory=4096;c.n_results=c.completed_evals=c.peak_workers=0;c.totals=collections.Counter()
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

if __name__=="__main__":watchdog();scheduler()
