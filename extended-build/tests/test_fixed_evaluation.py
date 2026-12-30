#!/usr/bin/env python3
"""Offline tests of durable fixed matches and coordinator accounting."""
import collections
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))
import fixed_evaluation as fixed
from monitor_metrics import CycleMetrics

spec = importlib.util.spec_from_file_location("parallel_trainer", HERE / "parallel-trainer.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

SUITE = "classic-v1-p8-r12"
SHA = "a" * 64


def match(index):
    size, factions = fixed.scenario(index)
    m = {k: 0 for k in fixed.COUNTS}
    m.update(matches=1, wins=int(index % 2 == 0), baselineWins=index % 2, rounds=12,
             modelSeats=factions // 2, baselineSeats=factions // 2,
             modelSurvivors=factions // 2, baselineSurvivors=factions // 2,
             decisions=10, modelRounds=12*factions//2, baseRounds=12*factions//2)
    m.update({k: .3 for k in fixed.SCALARS})
    m.update({k: [.2]*n for k,n in fixed.ARRAYS.items()})
    m.update({k: {"farm_build": index+1} for k in fixed.EVENTS})
    return dict(index=index, map_size=size, factions=factions, metrics=m,
                decisions=10, spatial_decisions=5, executed_actions=4,
                invalid_actions=0, neural_end_turns=1, safety_stops=0)


def persistence():
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        cache = fixed.Cache(root, "runtime-a")
        s = cache.series(7, 8, SUITE, SHA)
        for i in [3,0,6]:
            s.store(match(i), "interrupted-run")
        # A new coordinator, stage 8 (same exact suite), same weights, same
        # environment can resume the partial set, even after process exit.
        restored = fixed.Cache(root,"runtime-a").series(8,8,SUITE,SHA)
        assert sorted(restored.rows) == [0,3,6]
        assert restored.rows[3] == dict(row=match(3),run="interrupted-run")
        assert not fixed.Cache(root,"runtime-b").series(7,8,SUITE,SHA).rows
        assert not cache.series(7,8,SUITE,"b"*64).rows
        assert not cache.series(9,8,"classic-v1-p8-r13",SHA).rows
        assert cache.series(7,4,SUITE,SHA) is None
        for stage in [0,1,2,3,4,5,6,10]:
            assert cache.series(stage,8,SUITE,SHA) is None
        bad=match(1);bad["invalid_actions"]=1
        restored.store(bad, "bad")
        bad=match(1);bad["map_size"]=99
        restored.store(bad, "bad")
        assert sorted(fixed.Cache(root,"runtime-a").series(9,8,SUITE,SHA).rows)==[0,3,6]
        # Bit corruption, schema mismatch and logically malformed values all fail closed.
        env=json.loads(restored.path.read_text())
        env["data"]["rows"]["3"]["row"]["metrics"]["wins"]=9
        restored.path.write_text(json.dumps(env))
        assert not cache.series(7,8,SUITE,SHA).rows
        env["sha256"]=fixed.checksum(env["data"])
        restored.path.write_text(json.dumps(env))
        assert not cache.series(7,8,SUITE,SHA).rows
        # Invalid file must not prevent a new verified measurement.
        fresh=cache.series(7,8,SUITE,SHA)
        fresh.store(match(7),"fresh")
        assert list(cache.series(9,8,SUITE,SHA).rows)==[7]
        # Storage cap only affects files created by the cache.
        unrelated=cache.directory/"notes.txt";unrelated.write_text("untouched")
        with patch.object(fixed,"MAX_SERIES",3):
            for i in range(7):
                cache.series(7,8,SUITE,hashlib.sha256(str(i).encode()).hexdigest()).store(match(0),"run")
            assert len(list(cache.directory.glob("*.json")))==3
        assert unrelated.read_text()=="untouched"
        assert not list(cache.directory.glob("*.tmp"))
        # Fingerprint includes file contents, not mtime or checkout path.
        assets=root/"assets";assets.mkdir();(assets/"map").write_bytes(b"first")
        before=fixed.tree_hash(assets)
        (assets/".lwjgl").mkdir();(assets/".lwjgl"/"temp").write_bytes(b"noise")
        assert fixed.tree_hash(assets,(".lwjgl",))==before
        (assets/"map").write_bytes(b"second")
        assert fixed.tree_hash(assets,(".lwjgl",))!=before
    print("FIXED CACHE PARTIAL RECOVERY, IDENTITY, CORRUPTION AND BOUNDED STORAGE PASS")


class Worker:
    def __init__(self,index,trace):
        self.index=index;self.trace=trace;self.job=None
        self.ready=True;self.retiring_since=None
    def dispatch(self,job):
        self.job=dict(job);self.trace.append(job)
    def poll(self):
        if not self.job:return None
        j=self.job;self.job=None
        return dict(match(j["index"]),stage=j["stage"],eval_group=j["eval_group"],
                    policy_version=j["policy_version"])


def coordinator(root, run_name, trace, enabled=True):
    run=root/run_name;run.mkdir()
    c=object.__new__(mod.Coordinator)
    c.run=run;c.config={"benchmark_id":SUITE};c.settings=dict(maps=[1,2,4],factions=[2,4,6])
    c.games=64;c.policy_version=2;c.prefetch_indices=set();c.frozen=root/"frozen.bin"
    c.active_workers=2;c.max_workers=2;c.guard=SimpleNamespace(limit=2);c.workers=[Worker(i,trace) for i in range(2)]
    c.digest=lambda p:hashlib.sha256(p.read_bytes()).hexdigest();c.inference=None
    c.serial=0;c.telemetry=lambda *_:None;c.set_phase=lambda p:c.metrics.switch(p);c.pause_if_needed=lambda:None
    c.last_memory_check=0;c.memory_tick=lambda t:setattr(c,"last_memory_check",t);c.available_memory=4096
    c.n_results=c.completed_evals=c.peak_workers=c.fixed_reused=c.fixed_fresh=0
    c.totals=collections.Counter();c.metrics=CycleMetrics();c.eval_history=[]
    c.fixed_cache=fixed.Cache(root,"same-runtime") if enabled else None
    return c


def coordination():
    with tempfile.TemporaryDirectory() as d:
        root=Path(d);model=root/"a.bin";model.write_bytes(b"actor");frozen=root/"frozen.bin";frozen.write_bytes(b"irrelevant")
        trace=[]
        first=coordinator(root,"first",trace)
        sha=first.digest(model)
        partial=first.fixed_cache.series(7,8,SUITE,sha)
        partial.store(match(0),"old");partial.store(match(4),"old")
        # Actual dispatcher should fill only missing indices in the historical
        # group. The heldout group still needs every fresh real match.
        output=first.evaluate_many([(7,8,model,None),(3,8,model,None)])
        expected=mod.merge_metrics([match(i)["metrics"] for i in range(8)])
        assert all({k:v for k,v in x.items() if k!="scenarios"}==expected for x in output)
        assert [j["index"] for j in trace if j["stage"]==7] and {j["index"] for j in trace if j["stage"]==7}==set(range(8))-{0,4}
        assert len([j for j in trace if j["stage"]==3])==8
        assert first.eval_collected==16 and first.fixed_reused==2 and first.fixed_fresh==6
        assert first.completed_evals==14 and first.metrics.snapshot()["eval_completed"]==14
        assert first.totals["decisions"]==140
        data=json.loads((first.run/"evaluation-batches.json").read_text())
        assert data["groups"][0]["reused"]==2 and data["groups"][0]["source_runs"]==["old"]
        # Cross-cycle reference: same actor under stage 8, no worker work at all.
        trace=[];second=coordinator(root,"second",trace)
        result=second.evaluate_many([(8,8,model,None)])
        assert result==output[:1] and trace==[] and second.eval_collected==8
        assert second.fixed_reused==8 and second.fixed_fresh==second.completed_evals==0
        assert second.metrics.snapshot()["eval_completed"]==0 and second.totals["decisions"]==0
        assert second.eval_history[0]["source_runs"]==["first","old"]
        # Disabling the cache always plays the full immutable series.
        trace=[];disabled=coordinator(root,"disabled",trace,False)
        assert disabled.evaluate_many([(8,8,model,None)])==result
        assert len(trace)==8 and disabled.fixed_reused==0 and disabled.fixed_fresh==8
    print("MIXED FRESH/CACHED EVALUATION, FULL AGGREGATES AND REAL GAME COUNTERS PASS")


if __name__=="__main__":
    persistence()
    with patch.object(mod,"save",lambda p,d:p.write_text(json.dumps(d,allow_nan=False))):
        coordination()
