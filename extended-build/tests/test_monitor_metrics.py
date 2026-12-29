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
from monitor_metrics import CycleMetrics,CPUUsage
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

def cpu():
    with tempfile.TemporaryDirectory() as t:
        root=Path(t);stat=root/"stat";proc=root/"proc";proc.mkdir()
        def put(pid,tick,start=100):
            d=proc/str(pid);d.mkdir(exist_ok=True)
            fields=["S"]+["0"]*49;fields[11]=str(tick);fields[19]=str(start)
            (d/"stat").write_text(f"{pid} (task with ) spaces) "+" ".join(fields))
        stat.write_text("cpu 100 0 0 100 0 0 0 0\ncpu0 60 0 0 40 0 0 0 0\ncpu1 40 0 0 60 0 0 0 0\n")
        put(12,10);put(13,20);sample=CPUUsage(stat,proc)
        assert sample.sample(12,[13])["cpu_percent"] is None
        stat.write_text("cpu 220 0 0 180 0 0 0 0\ncpu0 140 0 0 60 0 0 0 0\ncpu1 80 0 0 120 0 0 0 0\n")
        put(12,30);put(13,90);a=sample.sample(12,[13])
        assert a["cpu_percent"]==60 and [x["percent"] for x in a["cpu_threads"]]==[80,40]
        assert a["cpu_training_percent"]==45 and a["cpu_engine_percent"]==35 and a["cpu_trainer_percent"]==10
        assert a["cpu_training_cores"]==.9 and a["cpu_processes"]["13"]==70
        stat.write_text("cpu 320 0 0 280 0 0 0 0\ncpu0 190 0 0 110 0 0 0 0\ncpu1 130 0 0 170 0 0 0 0\n")
        put(12,40);put(13,999,101);b=sample.sample(12,[13])
        assert b["cpu_sample_partial"] and b["cpu_training_percent"]==5 and "13" not in b["cpu_processes"]
    print("CPU TICK DELTAS, PER-THREAD, PROCESS SHARE AND PID REUSE PASS")

def http_resources():
    import threading
    from urllib.request import urlopen,Request
    from urllib.error import HTTPError
    with tempfile.TemporaryDirectory() as t:
        root=Path(t)
        with monitor.server(root,0) as srv:
            thread=threading.Thread(target=srv.serve_forever,daemon=True);thread.start()
            base=f"http://127.0.0.1:{srv.server_port}"
            try:
                def status():
                    with urlopen(base+"/api/status") as response:return json.load(response)
                token=status()["play"]["control_token"]
                cfg=dict(workers=12,reserve_mib=1024,inference_batch=8)
                def post(config,token):
                    q=Request(base+"/api/resources",data=json.dumps({"resources":config}).encode(),headers={"Content-Type":"application/json","X-Antiyoy-Token":token},method="POST")
                    with urlopen(q) as response:return json.load(response)
                for config,key,code in [(cfg,"bad",403),(dict(cfg,workers=100),token,400)]:
                    try:post(config,key)
                    except HTTPError as exc:assert exc.code==code
                    else:raise AssertionError("Unsafe resources endpoint")
                saved=post(cfg,token)["resources"]
                assert saved==status()["resource_control"] and saved["workers"]==12
                assert not status()["running"]
            finally:srv.shutdown();thread.join(timeout=3)
    print("AUTHENTICATED RESOURCE API, VALIDATION AND PERSISTENCE PASS")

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

if __name__=='__main__':counters();cpu();api();http_resources()
