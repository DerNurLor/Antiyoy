"""Version-bound lookahead with stragglers, drift replay and explicit validation boundaries."""
import collections
import hashlib
import importlib.util
from pathlib import Path
import tempfile
from types import SimpleNamespace
import sys

HERE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(HERE))
spec=importlib.util.spec_from_file_location("parallel_trainer",HERE/"parallel-trainer.py")
mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
mod.memory_mib=lambda:4096

class Worker:
    def __init__(self,index,root):
        self.index=index;self.root=root;self.job=None;self.history=[];self.ticks=0
    def dispatch(self,job):
        assert self.job is None
        self.job=dict(job);self.history.append(dict(job));self.ticks=15 if job["index"]==0 else 1
        assert hashlib.sha256(Path(job["actor"]).read_bytes()).hexdigest()==job["actor_id"]
    def poll(self):
        if not self.job:return None
        self.ticks-=1
        if self.ticks>0:return None
        job=self.job;self.job=None
        assert hashlib.sha256(Path(job["actor"]).read_bytes()).hexdigest()==job["actor_id"]
        path=self.root/f'{job["id"]}.bin';path.write_bytes(b"test")
        return dict(index=job["index"],worker=self.index,stage=job["stage"],policy_version=job["policy_version"],
                    paths=[(path,0)],events={},turns=1,samples=1,map_size=1,factions=2,opponent_difficulty=1,curriculum="standard",
                    rollout_outcome=dict(learner_seats=1,survivors=1,contested_games=1,territory_wins=1,actual_finishes=0,actual_wins=0,
                                         land_sum=.6,farm_sum=.2,defense_sum=.4,rush_seats=0,opening_towers=0),
                    decisions=1,spatial_decisions=1,executed_actions=1,invalid_actions=0,neural_end_turns=0,safety_stops=0)

def unit():
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp);actor=root/"actor.bin";frozen=root/"frozen.bin"
        actor.write_bytes(b"A");frozen.write_bytes(b"F")
        c=object.__new__(mod.Coordinator);c.run=root
        c.args=SimpleNamespace(async_rollout=True,rollout_max_mib=64)
        c.settings=dict(games=16,teacher_games=0);c.games=0;c.policy_version=0
        c.prefetch_indices=set();c.prefetch_paths=[];c.prefetch_replayed=0;c.prefetch_used=0
        c.max_workers=c.active_workers=4;c.guard=SimpleNamespace(limit=4,reserve=1024,update=lambda *_:None)
        c.workers=[Worker(i,root) for i in range(4)]
        c.available_memory=4096;c.pressure_probe=SimpleNamespace(sample=lambda *_:{"level":"normal"});c.memory_emergency=mod.resources.MemoryEmergency();c.emergency_armed=False;c.last_memory_check=0;c.serial=0;c.inference=None
        c.digest=lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()
        c.set_phase=lambda *_:None;c.pause_if_needed=lambda:None;c.telemetry=lambda *_:None
        c.metrics=SimpleNamespace(result=lambda *_:None);c.events=collections.Counter();c.totals=collections.Counter()
        c.training_scenarios=collections.Counter();c.training_opponents=collections.Counter();c.training_curriculum=collections.Counter();c.training_matchups=mod.RolloutStats()
        c.peak_workers=c.n_results=0
        # Artificial KL rejection for every second prefetched game.
        checks=iter([0.,.1,0.,.1])
        c.optimizer=SimpleNamespace(behavior_kl=lambda *_:next(checks))
        first=c.matches(1,range(8),actor,frozen,{},range(8,16),{})
        assert [x["index"] for x in first]==list(range(8))
        prefetched=sorted(c.prefetch_indices)
        assert prefetched==[8,9],prefetched
        assert all(x["policy_version"]==0 for x in first)
        assert any(w.job and w.job["index"] in prefetched for w in c.workers)
        assert all(p.exists() for p in c.prefetch_paths)
        # Mutable progress paths are now replaced; pending games must still read v0.
        actor.write_bytes(b"B");frozen.write_bytes(b"G");c.policy_version=1;c.games=8
        second=c.matches(1,range(8,16),actor,frozen)
        assert [x["index"] for x in second]==list(range(8,16))
        assert c.prefetch_used==1 and c.prefetch_replayed==1
        assert sum(x["policy_version"]==0 for x in second)==1
        assert c.n_results==16 and c.training_scenarios["1:2"]==16 and c.training_curriculum["standard"]==16
        stats=c.training_matchups.snapshot()
        assert stats["games"]==16 and stats["missing"]==0 and stats["scenarios"]["1:2"]["territory_wins"]==16
        assert stats["curriculum"]["standard"]["actual_wins"]==0
        assert abs(stats["scenarios"]["1:2"]["defense_sum"]-6.4)<1e-8

        assert not c.prefetch_indices and not list(root.glob("pipeline-*.bin"))
        assert all(w.job is None for w in c.workers)
        # Version mismatch must never enter a new stage.
        c.prefetch_indices={17}
        try:c.matches(2,range(8),actor,frozen)
        except ValueError as exc:assert "evaluation boundary" in str(exc)
        else:raise AssertionError("Validation consumed a training prefetch")
    print("VERSION-BOUND PREFETCH, STALE REPLAY AND VALIDATION BOUNDARY PASS")
def outcome_unit():
    from rollout_stats import RolloutStats
    a=RolloutStats()
    def result(curriculum="standard",**updates):
        row=dict(learner_seats=1,survivors=1,contested_games=1,territory_wins=1,actual_finishes=1,actual_wins=1,
                 land_sum=.8,farm_sum=.15,defense_sum=.25,rush_seats=0,opening_towers=0)
        row.update(updates)
        return dict(map_size=1,factions=2,curriculum=curriculum,rollout_outcome=row)
    a.add(result())
    a.add(result("fortified_rush",rush_seats=1,opening_towers=3,actual_finishes=0,actual_wins=0))
    a.add(result(learner_seats=2,survivors=2,contested_games=0,territory_wins=0,actual_finishes=0,actual_wins=0))
    # Impossible rates or fabricated wins cannot inflate denominators.
    a.add(result(actual_finishes=0))
    a.add(result(learner_seats=2))
    a.add(result(land_sum=float("nan")))
    a.add(result("opening_rush",rush_seats=0))
    a.add(dict(map_size=1,factions=2))
    d=a.snapshot();x=d["scenarios"]["1:2"]
    assert d["games"]==3 and d["missing"]==5
    assert x["contested_games"]==2 and x["territory_wins"]==2 and x["actual_finishes"]==1 and x["actual_wins"]==1
    assert x["learner_seats"]==4 and x["survivors"]==4 and x["rush_seats"]==1 and x["opening_towers"]==3
    assert d["curriculum"]["fortified_rush"]["opening_towers"]==3
    # Offline read of real monitor/export code: no socket or GPU required.
    import io,json,monitor_export
    spec=importlib.util.spec_from_file_location("test_outcome_monitor",HERE/"training-monitor.py")
    monitor=importlib.util.module_from_spec(spec);spec.loader.exec_module(monitor)
    with tempfile.TemporaryDirectory() as t:
        root=Path(t);run=root/"runs"/"fixture";run.mkdir(parents=True)
        for name,value in (("progress.json",dict(ppo_games=3,training_matchups=d)),
                           ("neural-training-report.json",dict(ppo_games=3,training_matchups=d))):
            (run/name).write_text(json.dumps(value))
        (root/"history.jsonl").write_text(json.dumps(dict(event="completed",run="fixture",training_matchups=d))+"\n")
        diagnostics=monitor.training_diagnostics(root,"fixture")
        assert diagnostics[0]["training_matchups"]==d
        for mode in ("full","compact"):
            out=io.BytesIO();monitor_export.write_report(out,root,dict(diagnostics_runs=diagnostics),mode=mode)
            export=json.loads(out.getvalue())
            assert export["runs"][0]["neural-training-report.json"]["training_matchups"]==d
            assert export["runs"][0]["progress.json"]["training_matchups"]==d
            if mode=="full":assert export["history"][0]["training_matchups"]==d
    print("PPO OUTCOMES: contested vs self-play, genuine finish, invalid statistics, opening towers, monitor and exports PASS")

if __name__=="__main__":
    unit()
    outcome_unit()
