"""Deterministic clock + monitor API regressions; no GPU/Java required."""
import fcntl
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import time
HERE=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(HERE))
from monitor_metrics import CycleMetrics
spec=importlib.util.spec_from_file_location('monitor',HERE/'training-monitor.py')
monitor=importlib.util.module_from_spec(spec);spec.loader.exec_module(monitor)

def counters():
    now=[0.];m=CycleMetrics(lambda:now[0])
    now[0]=10.;m.switch('rollout')
    now[0]=20.;m.result(1,1000);m.result(1,1200);m.result(0,800)
    a=m.snapshot();assert a['recent_rollout_games_per_hour']==1080 and a['effective_games_per_hour']==360
    assert a['recent_rollout_samples_per_second']==300 and a['collected_ppo_games']==2
    m.switch('optimization');now[0]=35.;m.switch('paused');b=m.snapshot()
    now[0]=500.;c=m.snapshot();assert b['effective_games_per_hour']==c['effective_games_per_hour'] and c['phase_durations']['paused']==465
    assert c['recent_rollout_games_per_hour']==1080
    m.switch('evaluation');now[0]=510.;m.result(2);d=m.snapshot()
    assert d['eval_completed']==1 and d['collected_ppo_games']==2 and d['effective_games_per_hour']==160 and d['recent_rollout_games_per_hour']==1080
    m.switch('rollout');now[0]=580.;m.result(1,200);e=m.snapshot()
    assert e['effective_games_per_hour']<d['effective_games_per_hour'] and e['collected_ppo_games']==3
    print('MONOTONIC PHASE RATES, PAUSE, ROLLOUT AND EVAL COUNTS PASS')

def api():
    def write(path,d):path.write_text(json.dumps(d))
    with tempfile.TemporaryDirectory() as t:
        root=Path(t);run=root/'runs'/'run';run.mkdir(parents=True)
        worker0=run/'workers'/'0';worker1=run/'workers'/'1';worker0.mkdir(parents=True);worker1.mkdir()
        write(root/'state.json',{'active':'run','ppo_games':12,'ppo_samples':100})
        write(run/'progress.json',{'ppo_games':4,'ppo_samples':50});write(run/'config.json',{'backend':'cpu','games':64})
        now=lambda:int(time.time()*1000)
        p={'telemetry_version':2,'timestamp_ms':now(),'backend':'cpu','phase':'rollout','workers':2,'worker_states':[{'id':0,'job':{'stage':1,'index':5,'id':'9'}},{'id':1,'job':{'stage':1,'index':7,'id':'10'}}]}
        write(run/'parallel.json',p)
        first={'stage':1,'match_index':6,'job_id':'9','timestamp_ms':now(),'cells':[[0,0,0,0,0]],'ppo_games':900}
        write(worker0/'live.json',first);write(run/'live.json',first)
        with (root/'.lock').open('w') as f:
            fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
            d=monitor.status(root,1);assert d['live'] is None and not d['live_fresh'] and d['selected_worker']==1
            assert (worker1/'.monitor-heartbeat').exists() and not (worker0/'.monitor-heartbeat').exists()
            d=monitor.status(root,0);assert d['live_fresh'] and d['live']['worker']==0 and d['live']['ppo_games']==4
            # Auto follows the busy worker without touching idle JVMs, and honors
            # manual inspection + a sticky preferred worker while it is active.
            d=monitor.status(root,"auto",preferred=0);assert d["selected_worker"]==0 and d["snapshot_status"]=="live"
            p["worker_states"][0]["job"]=None
            write(run/"parallel.json",p)
            d=monitor.status(root,"auto",preferred=0);assert d["selected_worker"]==1 and d["snapshot_status"]=="waiting"
            (worker0/".monitor-heartbeat").unlink()
            d=monitor.status(root,0);assert d["selected_worker"]==0 and d["snapshot_status"]=="idle" and d["live"] and not d["live_fresh"]
            assert not (worker0/".monitor-heartbeat").exists()
            p["worker_states"][0]["job"]={"stage":1,"index":5,"id":"9"}
            write(run/"parallel.json",p)
            old=dict(first,timestamp_ms=now()-25000);write(worker0/"live.json",old)
            d=monitor.status(root,0);assert d["snapshot_status"]=="stale" and d["snapshot_age_ms"]>=25000
            write(worker0/"live.json",first)
            p['worker_states'][0]['job']['id']='11';write(run/'parallel.json',p);assert not monitor.status(root,0)['live_fresh']
            assert monitor.status(root,0)["snapshot_status"]=="previous"
            p['worker_states'][0]['job']['id']='9';p['phase']='optimization';write(run/'parallel.json',p);assert not monitor.status(root,0)['live_fresh']
            p['phase']='rollout';p['timestamp_ms']=now()-20000;write(run/'parallel.json',p);assert not monitor.status(root,0)['parallel_fresh']
        d=monitor.status(root,0);assert not d['parallel_fresh'] and not d['live_fresh']
        # Longer than the old 512 KiB tail; partial or invalid lines must be ignored.
        with (root/'history.jsonl').open('w') as f:
            for i in range(150):f.write(json.dumps({'event':'completed','run':str(i),'padding':'x'*6500})+'\n')
            f.write('{incomplete')
        d=monitor.status(root,0);assert len(d['history'])==120 and d['history'][0]['run']=='30' and d['history'][-1]['run']=='149'
        assert 'history' not in monitor.status(root,0,d['history_revision'])
        print('EXACT WORKER, CURRENT JOB, STALENESS AND LARGE HISTORY PASS')

if __name__=='__main__':counters();api()
