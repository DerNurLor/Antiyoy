"""CPU/CUDA AYN4 parity, PPO + Adam, and optional two real multi-worker cycles."""
import argparse
import hashlib
import importlib.util
import json
import os
import signal
import pathlib
import struct
import subprocess
import sys
import tempfile
import threading
import time

import numpy as np
import torch

HERE=pathlib.Path(__file__).resolve().parents[1]
REPO=HERE.parent
sys.path.insert(0,str(HERE))
from torch_policy import Policy,Optimizer,Rollouts,INPUTS,FIELDS,SIZES,read_ayn4,digest
from test_monitor import monitor,request,post

# Pure Java forward is the oracle for both heads, mask behavior and the byte-exact converter.
JAVA=r'''
import java.io.*;
import java.util.Locale;
import yio.tro.antiyoy.ai.neural.NeuralPolicy;
public class ParallelPolicyProof{
 public static void main(String[] args)throws Exception{
  NeuralPolicy p=new NeuralPolicy(81278123);
  try(FileOutputStream s=new FileOutputStream(args[0])){p.write(s);}
  float[] x=new float[896];for(int i=0;i<x.length;i++)x[i]=(i%17-8)/9f;
  float[][] c=new float[3][60];for(int a=0;a<3;a++)for(int j=0;j<60;j++)c[a][j]=(a*7+j%11-6)/13f;
  NeuralPolicy.Output o=p.forward(x,37,1),q=p.forwardSpatial(x,c,1);
  System.out.printf(Locale.ROOT,"%.9f %.9f %.9f %.9f %.9f %.9f %.9f %.9f%n",
       o.value,o.probabilities[0],o.probabilities[2],o.probabilities[5],q.value,q.probabilities[0],q.probabilities[1],q.probabilities[2]);
 }
}
'''

def proof(root):
    root.mkdir(exist_ok=True,parents=True)
    (root/"ParallelPolicyProof.java").write_text(JAVA)
    src=REPO/"core/src/yio/tro/antiyoy/ai/neural/NeuralPolicy.java"
    subprocess.run(["javac","-d",str(root),str(src),str(root/"ParallelPolicyProof.java")],check=True)
    model=root/"seed.bin"
    expected=np.fromstring(subprocess.check_output(["java","-cp",str(root),"ParallelPolicyProof",str(model)],text=True),sep=" ")
    assert len(expected)==8
    actor=Policy();actor.import_weights(model)
    x=torch.tensor([[(i%17-8)/9 for i in range(INPUTS)]],dtype=torch.float32)
    c=torch.tensor([[[(a*7+j%11-6)/13 for j in range(60)] for a in range(3)]],dtype=torch.float32)
    logits,v=actor(x,torch.tensor([37]));q,w=actor(x,torch.tensor([7]),c)
    actual=[v.item(),*logits.softmax(-1)[0,[0,2,5]].tolist(),w.item(),*q.softmax(-1)[0].tolist()]
    assert np.allclose(actual,expected,rtol=2e-5,atol=2e-6),(actual,expected)
    actor.export(root/"roundtrip.bin")
    assert model.read_bytes()==(root/"roundtrip.bin").read_bytes()
    print("AYN4 PYTORCH EXACT FORMAT AND BOTH JAVA HEADS PASS",flush=True)
    for device in ["cpu"]+(["cuda"] if torch.cuda.is_available() else []):
        # Real old probabilities from the unchanged policy; one sample per head/different action.
        files=[]
        for kind,n in enumerate((48,48)):
            a=np.zeros((n,SIZES[kind]),dtype="<f4")
            a[:,:INPUTS]=x.numpy()
            a[:,INPUTS:INPUTS+2]=([37,2] if kind==0 else [7,1])
            a[:,INPUTS+2]=actual[2] if kind==0 else actual[6]
            a[:,INPUTS+3]=np.linspace(-1,1,n)
            a[:,INPUTS+4]=.3
            a[:,INPUTS+5]=-1
            if kind:
                a[:,FIELDS:FIELDS+180]=c.numpy().reshape(-1)
            path=root/f"{device}-{kind}.bin";a.tofile(path);files.append((path,kind))
        opt=Optimizer(model,device,32,2,False,4)
        kl=opt.behavior_kl(files);assert kl is not None and abs(kl)<1e-5,kl
        rollout=Rollouts(files);assert opt.train(rollout)==96;rollout.close()
        assert 0<=opt.last_entropy<=1 and opt.last_critic_mae>=0
        assert opt.last_explained_variance is None # identical return targets
        trained=root/f"{device}-trained.bin";sha=opt.model.export(trained)
        assert not np.array_equal(read_ayn4(model),read_ayn4(trained))
        adam=root/f"{device}.pt";opt.save(adam,sha)
        restored=Optimizer(trained,device,32,2,False,4)
        assert restored.restore(adam,sha) and len(restored.adam.state)>0
        assert not restored.restore(adam,digest(model))
        assert np.isfinite(read_ayn4(trained)).all()
        print(f"PYTORCH PPO BOTH HEADS AND ADAM RESUME PASS {device}",flush=True)
    return model

def integration(root,seed):
    root.mkdir(parents=True,exist_ok=True)
    with monitor.server(root,0) as httpd:
        thread=threading.Thread(target=httpd.serve_forever,daemon=True);thread.start()
        base=f"http://127.0.0.1:{httpd.server_port}"
        cmd=[sys.executable,str(HERE/"train-forever.py"),"--data-dir",str(root),"--cycles","2",
             "--seed-model",str(seed),"--backend","cpu","--workers","2","--worker-heap","512m",
             "--minibatch","128","--epochs","1","--games","8","--teacher-games","0","--rounds","12",
             "--validation","8","--test","8","--benchmark-games","8","--benchmark-rounds","12","--nice","0"]
        p=subprocess.Popen(cmd)
        seen=False;played=False;forced_retry=False;recovered_worker=False
        try:
            deadline=time.monotonic()+360
            while p.poll() is None:
                if time.monotonic()>deadline:raise TimeoutError("Parallel integration exceeded 6 minutes")
                d=request(base);parallel=d.get("parallel",{})
                if parallel.get("busy",0)>=2:seen=True
                if parallel.get("worker_restarts",0)>0:recovered_worker=True
                # Kill only a JVM in this temporary integration run; the other
                # worker and accepted PPO data must survive.
                if not forced_retry and parallel.get("phase") in ("rollout","evaluation"):
                    target=next((w for w in parallel.get("worker_states",[]) if w.get("id")==1 and w.get("status") in ("playing","starting","idle")),None)
                    if target and target.get("pid"):
                        try:
                            os.kill(target["pid"],signal.SIGKILL);forced_retry=True
                        except ProcessLookupError:pass
                if forced_retry and recovered_worker and not played and parallel.get("workers")==2 and parallel.get("phase") in ("rollout","evaluation","optimization"):
                    played=True
                    token=d["play"]["control_token"];run=d["active_run"]
                    post(base,"start",token,{"model":"current","size":1,"bots":1})
                    until=time.monotonic()+120
                    while time.monotonic()<until:
                        s=request(base);play=s["play"]
                        if play.get("error"):raise AssertionError(play["error"])
                        if play.get("paused") and play.get("game") and play.get("frame"):break
                        time.sleep(.2)
                    else:raise TimeoutError("Parallel browser session did not start")
                    path=root/"runs"/run/"paused-policy.bin"
                    assert play["model_verified"] and play["game"]["loaded_model_sha256"]==digest(path)
                    assert s["parallel"]["phase"]=="paused"
                    other=json.loads(request(base,"/api/status?worker=1"))
                    assert other.get("parallel",{}).get("workers")==2
                    if other.get("live") and other["live"].get("worker")==1:
                        assert other["live"]["cells"]
                    post(base,"resume",token)
                    print("PARALLEL BROWSER SNAPSHOT AND RESUME PASS",flush=True)
                time.sleep(.15)
            assert p.returncode==0
            d=request(base);assert played
            state=d["state"];assert state["completed_cycles"]==2 and state["ppo_games"]==16
            rows=d["history"];assert len(rows)==2
            for i,h in enumerate(rows):
                run=root/"runs"/h["run"]
                r=json.loads((run/"neural-training-report.json").read_text())
                if r.get("worker_restarts",0)>0:recovered_worker=True
                assert r["backend"]=="cpu" and r["parallel_workers"]==2 and r["peak_parallel_workers"]==2
                assert r["optimizer_restored"]==(i!=0),r
                assert r["ppo_games"]==8 and r["ppo_samples"]>100 and r["invalid_actions"]==0 and r["spatial_decisions"]>0
                perf=r["performance"];assert perf["collected_ppo_games"]==8 and perf["collected_samples"]==r["ppo_samples"] and perf["eval_completed"]>0
                tele=json.loads((run/"parallel.json").read_text());assert tele["telemetry_version"]==2 and tele["phase"]=="complete" and tele["rollout_mib"]==0
                assert tele["performance"]["collected_ppo_games"]==8
                assert r["fixed_candidate"]["matches"]==8 and r["fixed_reference"]["matches"]==8
                plan=r["evaluation_plan"]
                assert plan["fixed_cache_enabled"]
                assert plan["fixed_fresh_matches"]+plan["fixed_reused_matches"]==16
                # Whether the first candidate is promoted or not, the second
                # incumbent's exact fixed series has already been measured.
                assert plan["fixed_reused_matches"]>=(8 if i else 0),plan
                assert (plan["fixed_reused_matches"]==0)==(i==0),plan
                measured=json.loads((run/"evaluations.json").read_text())["rows"]
                assert perf["eval_completed"]+plan["fixed_reused_matches"]==sum(x["metrics"]["matches"] for x in measured)
                assert sum(x["matches"] for x in r["fixed_candidate"]["scenarios"])==8
                assert r["ppo_metrics"] and 0<=r["ppo_metrics"][-1]["entropy"]<=1
                assert (run/"validation.json").is_file() and (run/"evaluations.json").is_file()
                assert sum(r["training_scenarios"].values())==8
                assert r["benchmark_id"]=="classic-v1-p8-r12" and h["backend"]=="cpu"
                assert (run/"selected-optimizer.pt").is_file()
                assert not list((run/"workers").glob("*/*-ayn4.bin")), "Worker checkpoint copies were not cleaned"
                assert np.isfinite(read_ayn4(run/"neural-policy.bin")).all()
            assert forced_retry and recovered_worker, "Real JVM recovery was not exercised"
            if (root/"torch-optimizer.pt").is_file():
                assert json.loads((root/"torch-optimizer.json").read_text())["model_sha256"]==digest(root/"working-policy.bin")
            else:
                assert rows[-1].get("rollback_sha256"),"Missing optimizer without rollback"
            print("TWO REAL PARALLEL CYCLES, FIXED BENCHMARK AND ADAM PERSISTENCE PASS",flush=True)
        finally:
            if p.poll() is None:
                p.terminate();p.wait(timeout=45)
            httpd.shutdown();thread.join()

if __name__=="__main__":
    torch.set_num_threads(1)
    parser=argparse.ArgumentParser()
    parser.add_argument("--integration",type=pathlib.Path)
    args=parser.parse_args()
    with tempfile.TemporaryDirectory() as d:
        seed=proof(pathlib.Path(d))
        if args.integration:integration(args.integration,seed)
