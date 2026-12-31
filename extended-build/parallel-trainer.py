#!/usr/bin/env python3
"""Persistent real-engine workers + PyTorch PPO. Invoked by train-forever.py."""
import argparse
import collections
import json
import math
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
import training_profile as profiles
import benchmark
import neural_league as league
import autonomous_league as evolution
import model_format as formats
import resource_plan as resources
import native_bootstrap
import human_replay
import search_distill
import checkpoint_commit
import fixed_evaluation
from rollout_stats import RolloutStats
from monitor_metrics import CycleMetrics, CPUUsage, system_memory

def save(path, data):
    from torch_policy import atomic
    atomic(path, (json.dumps(data, ensure_ascii=False, allow_nan=False)+"\n").encode())

def read(path, default=None):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return default

def memory_mib():
    try:
        stats = {line.split(":")[0]: int(line.split()[1])//1024 for line in Path("/proc/meminfo").read_text().splitlines() if len(line.split()) >= 2}
        return resources.effective_available_mib(stats["MemAvailable"])
    except (OSError, ValueError, KeyError):
        return 4096

def heap_mib(value):
    v=value.lower()
    if v.endswith("g"):return int(float(v[:-1])*1024)
    if v.endswith("m"):return int(float(v[:-1]))
    raise ValueError("Worker heap: use e.g. 768m or 1g")

def choose_workers(request,heap,reserve=1536,mode="balanced",cap=0):
    cores=resources.logical_cpus()
    return request or resources.worker_capacity(cores,memory_mib(),heap_mib(heap),reserve,mode,cap)


def merge_metrics(parts):
    """Exact sums before division, equivalent to Java Metrics.json across matches."""
    if not parts:raise ValueError("Empty evaluation")
    sums = {}
    for part in parts:
        if part["matches"]!=1:raise ValueError("Expected one real match")
        for key,value in part.items():
            if isinstance(value,list):
                dst=sums.setdefault(key,[0]*len(value))
                for i,x in enumerate(value):dst[i]+=x
            elif isinstance(value,dict):
                dst=sums.setdefault(key,collections.Counter());dst.update(value)
            else:sums[key]=sums.get(key,0)+value
    s=sums
    out={dst:s[src] for dst,src in (("matches","matches"),("wins_by_territory","wins"),
        ("opponent_wins","baselineWins"),("ties","ties"),("actual_wins","actualWins"),
        ("actual_finishes","actualGames"),("model_seats","modelSeats"),("baseline_seats","baselineSeats"),
        ("model_survivors","modelSurvivors"),("baseline_survivors","baselineSurvivors"),("rounds","rounds"),
        ("decisions","decisions"),("model_events","modelEvents"),("baseline_events","baselineEvents"))}
    for side,letter,seats,survivors in (("model","model",s["modelSeats"],s["modelSurvivors"]),
                                        ("baseline","base",s["baselineSeats"],s["baselineSurvivors"])):
        prefix=side+"_"
        out[prefix+"mean_territory"]=round(s["modelShare" if letter=="model" else "baselineShare"]/max(1,seats),6)
        for key,item,digits in (("quality","Quality",6),("profit","Profit",4)):
            out[prefix+"mean_"+key]=round(s[letter+item]/max(1,seats),digits)
        for i,key in enumerate(("farm_density","fortified_border","economy","army_ready","quality","profit")):
            if i<4:out[prefix+"mean_"+key]=round(s[letter+"Stats"][i]/max(1,seats),6)
            out[prefix+"survivor_mean_"+key]=round(s[letter+"SurvivorStats"][i]/survivors,6) if survivors else None
        if letter+"Placement" in s:
            out[prefix+"mean_placement"]=round(s[letter+"Placement"]/max(1,seats),6)
        for key,item in (("farms","Farms"),("towers","Towers")):
            out[prefix+key+"_built_per_100_rounds"]=round(100*s[letter+item]/max(1,s[letter+"Rounds"]),4)
    return out

def scenario_metrics(results):
    groups=collections.defaultdict(list)
    for row in results:
        if "map_size" in row and "factions" in row:
            groups[(row["map_size"],row["factions"])].append(row["metrics"])
    return [dict(map_size=size,factions=factions,**merge_metrics(parts)) for (size,factions),parts in sorted(groups.items())]


def objective(m):
    return m["wins_by_territory"]/m["matches"]+m["model_mean_territory"]-m["baseline_mean_territory"]+.65*(m["model_mean_quality"]-m["baseline_mean_quality"])

class Worker:
    def __init__(self,index,run,classpath,config,heap,env,java,native_dir,stall_seconds=300):
        self.index=index
        self.path=run/"workers"/str(index)
        self.path.mkdir(parents=True,exist_ok=True)
        # Reusing a retired slot must never replay its last completed request.
        for name in ("request.json","result.json","result.json.tmp",".monitor-heartbeat"):
            (self.path/name).unlink(missing_ok=True)
        self.ready=False;self.retiring_since=None;self.created=time.monotonic()
        env=dict(env)
        for name in ("NEURAL_PAUSE_REQUEST","NEURAL_PAUSE_ACK","NEURAL_BENCHMARK_ARCHIVE"):
            env.pop(name,None)
        if index:env.pop("NEURAL_PLAY_RUNTIME",None)
        env.update(NEURAL_ROLLOUT_WORKER="1",NEURAL_WORKER_WRITE_CHECKPOINTS="1" if index==0 else "0",LP_NUM_THREADS="1",MESA_GLTHREAD="false",NEURAL_WATCH_FILE=str(self.path/".monitor-heartbeat"))
        self.env=env
        options=native_bootstrap.jvm_args(self.path/"tmp",native_dir)
        self.command=[java,"-Xmx"+heap,"-XX:ActiveProcessorCount=2","-XX:+UseSerialGC",*options,
            "-cp",classpath,"yio.tro.antiyoy.NeuralTrainingLauncher",str(self.path),str(config["teacher_games"]),
            str(config["games"]),str(run/"start-policy.bin"),str(run/"reference-policy.bin"),
            str(config["seed"]),str(config["validation"]),str(config["test"]),"0",str(config["rounds"]),
            "1" if config["large_maps"] else "0"]
        self.log=(self.path/"engine.log").open("ab")
        self.job=None;self.stopped=False;self.paused_at=None
        self.stall_seconds=stall_seconds;self.restarts=0;self.attempt=0;self.last_error=None
        self.last_progress=time.monotonic();self.last_probe=0.;self.progress_info=None;self.progress_key=None
        try:self.spawn()
        except BaseException:
            self.log.close();raise

    def spawn(self):
        for name in ("stop","ready.json","worker-progress.json","live.json"):
            (self.path/name).unlink(missing_ok=True)
        self.process=subprocess.Popen(self.command,cwd=REPO/"assets",env=self.env,stdout=self.log,stderr=subprocess.STDOUT)
        self.last_progress=time.monotonic();self.last_probe=0.;self.progress_key=None;self.progress_info=None

    def check(self):
        code=self.process.poll()
        if code is not None:
            tail=(self.path/"engine.log").read_bytes()[-5000:].decode(errors="replace")
            raise RuntimeError(f"Worker {self.index} exited ({code}):\n{tail}")

    def dispatch(self, job):
        if self.job is not None:raise RuntimeError("Busy worker")
        self.job=dict(job);self.attempt=0;self.last_error=None
        self.last_progress=time.monotonic();self.last_probe=0.;self.progress_info=None;self.progress_key=None
        save(self.path/"request.json",self.job)

    def restart(self,reason):
        # The old process MUST be reaped before deleting its uncommitted output.
        # Never retry malformed or illegal results, only crashes/lack of progress.
        if self.attempt>=2:
            raise RuntimeError(f"Worker {self.index+1}: retry limit reached ({reason}); committed checkpoint retained")
        self.attempt+=1;self.restarts+=1;self.last_error=reason
        print(f"WORKER RETRY {self.index+1} {self.attempt}/2 {reason}",flush=True)
        self.resume()
        if self.process.poll() is None:
            self.process.terminate()
            try:self.process.wait(timeout=2)
            except subprocess.TimeoutExpired:self.process.kill();self.process.wait()
        if self.job:
            # Nothing has accepted this job yet. Replay exactly the original seed,
            # stage, actor/frozen hashes and policy version, with the same index.
            for head in ("family","spatial","search-family","search-spatial"):
                (self.path/(self.job["id"]+"-"+head+".bin")).unlink(missing_ok=True)
        for name in ("request.json","result.json","result.json.tmp","worker-progress.json.tmp","live.json.tmp"):
            (self.path/name).unlink(missing_ok=True)
        self.spawn()
        if self.job:save(self.path/"request.json",self.job)

    def health(self):
        if self.stopped:return
        code=self.process.poll()
        if code is not None:
            # An idle crash after a valid result does not invalidate that result.
            self.restart(f"JVM exited ({code})");return
        if not self.job:return
        now=time.monotonic()
        if now-self.last_probe<.5:return
        self.last_probe=now
        progress=read(self.path/"worker-progress.json",{})
        if progress and progress.get("job_id")==self.job["id"]:
            key=tuple(progress.get(x) for x in ("phase","loops","round","turns"))
            if key!=self.progress_key:
                self.progress_key=key;self.last_progress=now
            self.progress_info=progress
        if self.stall_seconds and now-self.last_progress>=self.stall_seconds:
            self.restart(f"no engine progress for {self.stall_seconds}s")

    def poll(self):
        if self.job is None:
            self.health();return None
        result=read(self.path/"result.json")
        if not result or result.get("id")!=self.job["id"]:
            self.health();return None
        if result.get("stage")!=self.job["stage"]:raise ValueError("Worker phase mismatch")
        if result.get("actor_id")!=self.job["actor_id"] or result.get("frozen_id")!=self.job["frozen_id"] or result.get("policy_version")!=self.job["policy_version"]:
            raise ValueError("Worker policy identity mismatch")
        if result.get("invalid_actions")!=0:raise ValueError("Illegal neural action in rollout")
        if result.get("remote_inference") is True and result.get("actor_weight_bytes")!=0:
            raise ValueError("External inference worker retained local weights")
        job=self.job;self.job=None
        result["index"]=job["index"];result["worker"]=self.index;result["policy_version"]=job["policy_version"]
        result["eval_group"]=job.get("eval_group")
        result["paths"]=[(self.path/(job["id"]+"-"+head+".bin"),i) for i,head in enumerate(("family","spatial"))] if job["stage"]<2 else []
        if job["stage"]==11:result["search_paths"]=[self.path/(job["id"]+"-search-"+head+".bin") for head in ("family","spatial")]
        self.attempt=0;self.progress_info=None
        return result

    def state(self):
        job=self.job and {k:self.job[k] for k in ("stage","index","id","match_total")}
        age=round(max(0.,(self.paused_at if self.stopped else time.monotonic())-self.last_progress),1) if job else None
        status="paused" if self.stopped else "idle" if not job else "retrying" if self.attempt and not self.progress_info else "starting" if not self.progress_info else "slow" if age>=60 else "playing"
        return dict(id=self.index,pid=self.process.pid,job=job,status=status,progress=self.progress_info,progress_age_seconds=age,attempt=self.attempt,restarts=self.restarts,last_error=self.last_error)

    def pause(self):
        if not self.stopped and self.process.poll() is None:
            self.process.send_signal(signal.SIGSTOP);self.stopped=True;self.paused_at=time.monotonic()

    def resume(self):
        if self.stopped:
            if self.process.poll() is None:self.process.send_signal(signal.SIGCONT)
            self.last_progress+=max(0.,time.monotonic()-self.paused_at)
        self.stopped=False;self.paused_at=None

    def close(self):
        self.resume()
        if self.process.poll() is None:
            (self.path/"stop").touch()
            try:self.process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.process.terminate()
                try:self.process.wait(timeout=6)
                except subprocess.TimeoutExpired:self.process.kill();self.process.wait()
        self.log.close()

class Coordinator:
    def __init__(self,args):
        import torch
        from torch_policy import Optimizer,digest
        self.args=args;self.run=args.run;self.root=self.run.parent.parent
        self.config=read(self.run/"config.json")
        self.settings=profiles.validate(self.config["profile"])
        self.config.update(self.settings)
        self.config["large_maps"]=any(x>=9 for x in self.settings["maps"])
        self.default_workers=choose_workers(args.workers,args.worker_heap,args.ram_reserve_mib,args.resource_mode,args.auto_worker_cap)
        self.worker_ceiling=resources.worker_ceiling(resources.logical_cpus(),self.default_workers)
        self.resource_error=None
        try:self.control=resources.load_control(self.root)
        except (OSError,ValueError) as exc:self.control=dict(resources.CONTROL_DEFAULT);self.resource_error=str(exc)
        self.max_workers=min(self.worker_ceiling,self.control["workers"] or self.default_workers)
        reserve=self.control["reserve_mib"] or args.ram_reserve_mib
        self.guard=resources.MemoryGuard(self.max_workers,reserve)
        self.pressure_probe=resources.MemoryPressure()
        self.pressure=self.pressure_probe.sample(time.monotonic())
        self.memory_emergency=resources.MemoryEmergency();self.emergency_armed=False
        self.worker_factory=None;self.last_resource_check=0.;self.retry_resource_after=0.;self.retired_restarts=0
        self.peak_pool=0
        self.last_memory_check=0.;self.available_memory=memory_mib()
        if args.workers and self.max_workers*(heap_mib(args.worker_heap)+320)+args.ram_reserve_mib>memory_mib():
            print("Warning: requested workers may exceed available RAM; use --workers 0 for automatic limit",flush=True)
        self.device=("cuda" if torch.cuda.is_available() else "cpu") if args.backend=="auto" else args.backend
        if self.device=="cuda" and not torch.cuda.is_available():raise RuntimeError("CUDA unavailable: check torch.cuda.is_available() in your virtualenv.")
        if self.device=="cuda" and args.tf32:torch.set_float32_matmul_precision("high")
        torch.set_num_threads(1 if self.device=="cuda" else max(1,min(3,(os.cpu_count() or 2)//2)))
        self.workers=[];self.serial=0
        self.started=time.monotonic();self.deadline=self.started+args.max_minutes*60 if args.max_minutes else math.inf
        self.paused_time=0;self.games=0;self.warmup=0;self.samples=0;self.total_samples=0
        self.last_model=self.run/"start-policy.bin"
        self.last_loss=None;self.phase="startup";self.metrics=CycleMetrics();self.cpu_usage=CPUUsage();self.cpu_sample={};self.last_cpu=0.
        self.eval_target=0;self.eval_collected=0;self.eval_stage=None;self.eval_groups=[];self.optimization_target=0;self.optimization_samples=0;self.optimization_steps=0;self.optimization_base_seconds=0.;self.last_packet_mib=0.;self.gpu_probe=None;self.gpu_util={}
        self.completed_evals=0;self.n_results=0;self.last_telemetry=0;self.last_gpu=0;self.gpu={}
        self.totals=collections.Counter();self.events=collections.Counter()
        self.optimizer=None
        self.human_learning={"status":"pending","accepted":False,"games":0,"samples":0}
        self.human_schedule=human_replay.valid_schedule(self.config.get("human_replay_schedule"))
        offset=self.config.get("human_ppo_offset",0)
        self.human_ppo_offset=offset if type(offset) is int and offset>=0 else 0
        self.human_history=[]
        self.search_learning=dict(status="pending" if self.settings["search_distill"] else "disabled",accepted=False,samples=0)
        self.rollout_target=0;self.rollout_collected=0;self.rollout_bytes=0;self.rollout_packets=[];self.optimized_samples=0
        self.inference=None
        self.architecture=self.config.get("architecture") or formats.details(self.last_model)
        self.peak_workers=0
        self.active_workers=self.max_workers
        # Compare actual rollout throughput at bounded concurrency levels. All games are used
        # for PPO; no artificial benchmark or extra training samples are added.
        self.tune_levels=sorted(set([max(1,self.max_workers-2 if args.resource_mode=="intensive" else self.max_workers//2),self.max_workers])) if args.workers==0 and self.control["workers"] is None else []
        self.tune_rates={}
        self.league=self.config.get("league")
        self.autonomous=evolution.enabled(self.league)
        if self.autonomous:self.human_learning={"status":"autonomous_disabled","accepted":False,"games":0,"samples":0}
        self.opponent_rollouts=collections.Counter()
        self.optimizer_restored=False
        self.policy_version=0
        self.prefetch_indices=set()
        self.prefetch_paths=[]
        self.prefetch_replayed=0
        self.prefetch_used=0
        self.learning_metrics=[]
        self.training_scenarios=collections.Counter();self.training_opponents=collections.Counter();self.training_curriculum=collections.Counter();self.training_matchups=RolloutStats()
        self.eval_history=[]
        self.fixed_cache=None;self.fixed_fresh=0;self.fixed_reused=0
        self.opt_cls=Optimizer;self.digest=digest

    def admission_limit(self,evaluation=False):
        target=self.max_workers if evaluation else self.active_workers
        return min(target,self.guard.limit,self.max_workers)

    def can_dispatch(self,w,evaluation=False):
        return (getattr(w,"ready",True) and getattr(w,"retiring_since",None) is None
                and w.index<min(self.max_workers,self.guard.limit) and w.job is None
                and sum(x.job is not None for x in self.workers)<self.admission_limit(evaluation))

    def apply_resource_control(self,control):
        changed=control["workers"]!=self.control["workers"]
        old_max=self.max_workers
        self.control=control
        self.max_workers=min(self.worker_ceiling,control["workers"] or self.default_workers)
        if changed:
            self.active_workers=self.max_workers
            # A manual live adjustment takes precedence over stale autotune results.
            self.tune_levels.clear()
            if control["workers"] is None and self.args.workers==0:
                smaller=max(1,self.max_workers-2 if self.args.resource_mode=="intensive" else self.max_workers//2)
                self.tune_levels=sorted({smaller,self.max_workers});self.tune_rates={}
        if control["workers"] is not None:self.active_workers=self.max_workers
        self.guard.reconfigure(self.max_workers,control["reserve_mib"] or self.args.ram_reserve_mib)
        if changed and self.max_workers>old_max:
            free=memory_mib()
            if free>=self.guard.reserve:
                extra=(free-self.guard.reserve)//(heap_mib(self.args.worker_heap)+320)
                self.guard.limit=max(self.guard.limit,min(self.max_workers,len(self.workers)+extra))
        if self.inference:
            self.inference.set_batch_limit(min(self.max_workers,control["inference_batch"] or self.args.inference_batch or self.max_workers))
        print("LIVE RESOURCES",control,"target",self.max_workers,flush=True)

    def memory_tick(self,now):
        # Match loops, setup and resource_tick may call this in quick succession.
        # Avoid noisy instantaneous swap rates and repeated throttle decisions.
        if self.last_memory_check and now-self.last_memory_check<.4:return
        self.available_memory=memory_mib()
        self.pressure=self.pressure_probe.sample(now)
        level=self.pressure["level"]
        self.guard.update(self.available_memory,now,level)
        self.last_memory_check=now
        emergency=self.memory_emergency.update(self.available_memory,now,self.guard.reserve,level)
        self.pressure["emergency"]=emergency
        if emergency["armed"]!=self.emergency_armed or emergency["stop_requested"]:
            # Always print actual evidence, rather than a generic RAM error.
            message=("Critical memory pressure: stopping at last committed checkpoint." if emergency["stop_requested"]
                     else "Memory protection armed; draining workers." if emergency["armed"] else "Memory protection recovered; training continues.")
            print(message,
                  f"MemAvailable={self.available_memory} MiB; reserve={self.guard.reserve} MiB; "
                  f"emergency threshold={emergency['low_ram_mib']} MiB; "
                  f"PSI full avg10={self.pressure.get('full_avg10',0):.2f}%; "
                  f"swap I/O={self.pressure.get('swap_io_mib_s',0):.2f} MiB/s; "
                  f"reason={emergency['reason']}; duration={emergency['elapsed_seconds']:.1f}s; "
                  f"worker limit={self.guard.limit}/{self.max_workers}",flush=True)
        self.emergency_armed=emergency["armed"]
        if emergency["stop_requested"]:
            self.telemetry(True)
            raise KeyboardInterrupt

    def resource_tick(self,force=False):
        # Called only by the coordinator, outside dispatch/accept loops. No
        # running game, pending rollout, policy/optimizer or checkpoint is replaced.
        if self.worker_factory is None:return
        now=time.monotonic()
        if not force and now-self.last_resource_check<.4:return
        self.last_resource_check=now
        try:
            control=resources.load_control(self.root)
            if control!=self.control:
                self.apply_resource_control(control);self.resource_error=None
        except (OSError,ValueError) as exc:self.resource_error=str(exc)
        self.memory_tick(now)
        if not self.workers:return
        w=self.workers[-1]
        if w.retiring_since is not None:
            # Graceful shutdown happens in the Java idle loop. Do not block PPO.
            if w.process.poll() is not None:
                self.retired_restarts+=w.restarts;w.close();self.workers.pop()
            elif now-w.retiring_since>8:w.process.kill()
            elif now-w.retiring_since>3:w.process.terminate()
            return
        if not w.ready:
            # Only one asynchronous spawn at a time (all lower slots are ready).
            status=read(w.path/"ready.json",{})
            if status.get("protocol")==2 and w.process.poll() is None:
                w.ready=True;self.resource_error=None
            elif w.process.poll() is not None or now-w.created>120 or status and status.get("protocol")!=2:
                self.resource_error="Worker initialization failed; existing games continue."
                self.retry_resource_after=now+15
                w.retiring_since=now
                (w.path/"stop").touch()
                return
            else:
                if len(self.workers)>min(self.max_workers,self.guard.limit):
                    w.retiring_since=now;(w.path/"stop").touch()
                return
        action=resources.pool_action(self.workers,min(self.max_workers,self.guard.limit),self.available_memory,self.guard.reserve,heap_mib(self.args.worker_heap))
        if action=="retire":
            w.retiring_since=now;(w.path/"stop").touch()
        elif action=="grow" and self.pressure["level"]=="normal" and now>=self.retry_resource_after:
            try:
                self.workers.append(self.worker_factory(len(self.workers)))
                self.peak_pool=max(self.peak_pool,len(self.workers))
                self.resource_error=None
            except (OSError,RuntimeError) as exc:
                self.resource_error=str(exc);self.retry_resource_after=now+15

    def resource_status(self):
        return dict(version=1,revision=self.control["revision"],requested_workers=self.control["workers"],
                    target_workers=self.max_workers,default_workers=self.default_workers,max_workers=self.worker_ceiling,
                    reserve_mib=self.guard.reserve,default_reserve_mib=self.args.ram_reserve_mib,
                    worker_heap_mib=heap_mib(self.args.worker_heap),
                    worker_start_required_mib=self.guard.reserve+heap_mib(self.args.worker_heap)+320,
                    inference_batch=self.inference.max_batch if self.inference else None,
                    default_inference_batch=self.args.inference_batch or None,
                    ready=sum(w.ready and w.retiring_since is None for w in self.workers),
                    starting=sum(not w.ready and w.retiring_since is None for w in self.workers),
                    retiring=sum(w.index>=min(self.max_workers,self.guard.limit) or w.retiring_since is not None for w in self.workers),
                    waiting_for_ram=len(self.workers)<self.max_workers and (self.pressure["level"]!="normal" or self.available_memory<self.guard.reserve+heap_mib(self.args.worker_heap)+320),
                    memory_pressure=self.pressure,
                    error=self.resource_error)

    def check_deadline(self):
        if time.monotonic()>self.deadline:raise TimeoutError("Parallel training deadline exceeded")

    def set_phase(self,phase):
        self.metrics.switch(phase);self.phase=phase

    def telemetry(self,force=False):
        now=time.monotonic()
        if not force and now-self.last_telemetry<.75:return
        self.last_telemetry=now
        if self.gpu_probe:
            proc,started=self.gpu_probe
            if proc.poll() is not None or now-started>2:
                if proc.poll() is None:proc.kill()
                try:
                    out,_=proc.communicate(timeout=.2)
                    rows=[line.split(',') for line in out.splitlines() if line.strip()]
                    # No guessing which GPU belongs to this process on multi-GPU hosts.
                    from_uuid=self.gpu.get('uuid')
                    row=next((x for x in rows if from_uuid and x[0].strip()==from_uuid),None)
                    if row is None and len(rows)==1:row=rows[0]
                    self.gpu_util=dict(utilization=int(row[1]),temperature=int(row[2]),gpu_sample_ms=int(time.time()*1000)) if proc.returncode==0 and row else {}
                except (ValueError,IndexError,OSError,subprocess.SubprocessError):self.gpu_util={}
                self.gpu_probe=None
        if now-self.last_gpu>2:
            self.last_gpu=now
            if self.device=="cuda":
                try:
                    import torch
                    free,total=torch.cuda.mem_get_info();props=torch.cuda.get_device_properties(torch.cuda.current_device())
                    uuid=getattr(props,'uuid',None)
                    self.gpu=dict(name=props.name,uuid=str(uuid) if uuid else None,vram_used_mib=round((total-free)/1048576),vram_total_mib=round(total/1048576),
                                  torch_reserved_mib=round(torch.cuda.memory_reserved()/1048576),torch_allocated_mib=round(torch.cuda.memory_allocated()/1048576),memory_sample_ms=int(time.time()*1000))
                except (OSError,ValueError,RuntimeError):self.gpu={}
                if not self.gpu_probe and shutil.which("nvidia-smi"):
                    try:self.gpu_probe=(subprocess.Popen(["nvidia-smi","--query-gpu=uuid,utilization.gpu,temperature.gpu","--format=csv,noheader,nounits"],stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True),now)
                    except OSError:self.gpu_util={}
        perf=self.metrics.snapshot();elapsed=max(.1,perf['active_seconds'])
        opt=self.optimizer;optimizing=self.optimization_target>0 and self.phase in ('optimization','paused')
        opt_seen=opt.last_optimized if opt and optimizing else 0
        opt_steps=opt.last_steps if opt and optimizing else 0
        self.optimization_samples=opt_seen if optimizing else self.optimization_samples
        self.optimization_steps=opt_steps if optimizing else self.optimization_steps
        opt_seconds=max(0.,perf['phase_durations'].get('optimization',0.)-self.optimization_base_seconds)
        opt_rate=round(opt_seen/opt_seconds,1) if optimizing and opt_seconds>=1 else None
        memory=system_memory();gpu=dict(self.gpu,**self.gpu_util)
        disk=shutil.disk_usage(self.run)
        if now-self.last_cpu>=.75:
            self.cpu_sample=self.cpu_usage.sample(os.getpid(),[w.process.pid for w in self.workers])
            self.cpu_sample["cpu_sample_ms"]=int(time.time()*1000)
            self.last_cpu=now
        cpu=dict(self.cpu_sample)
        worker_states=[]
        for w in self.workers:
            state=w.state()
            if w.retiring_since is not None:state["status"]="retiring"
            elif not w.ready:state["status"]="starting"
            elif w.index>=min(self.max_workers,self.guard.limit):state["draining"]=True
            state["cpu_percent_core"]=cpu.get("cpu_processes",{}).get(str(w.process.pid))
            worker_states.append(state)
        cpu.pop("cpu_processes",None)
        save(self.run/"parallel.json",dict(telemetry_version=2,timestamp_ms=int(time.time()*1000),backend=self.device,phase=self.phase,workers=len(self.workers),active_workers=min(self.admission_limit(self.phase=="evaluation"),sum(w.ready and w.retiring_since is None and w.index<self.max_workers for w in self.workers)),target_workers=self.max_workers,memory_limit=self.guard.limit,resource_mode=self.args.resource_mode,autotune=self.tune_rates,busy=sum(w.job is not None for w in self.workers),
             games=self.games,samples=self.samples,forced_decisions=self.totals["forced_decisions"],weightless_matches=self.totals["weightless_matches"],warmup_games=self.warmup,evaluation_games=self.completed_evals,rollout_results=self.n_results,
             games_per_hour=round(self.games*3600/elapsed,1),samples_per_second=round(self.samples/elapsed,1),
             available_ram_mib=memory.get('ram_available_mib'),ram_reserve_mib=self.guard.reserve,hardware=dict(memory,**cpu,disk_free_mib=round(disk.free/1048576),memory_pressure=self.pressure),resource_control=self.resource_status(),
             rollout_target=self.rollout_target,rollout_collected=self.rollout_collected,rollout_mib=round(self.rollout_bytes/1048576,1),rollout_max_mib=self.args.rollout_max_mib,last_packet_mib=self.last_packet_mib,rollout_packets=len(self.rollout_packets),optimized_samples=self.optimized_samples,
             optimization_target=self.optimization_target,optimization_samples=self.optimization_samples,optimization_steps=self.optimization_steps,optimization_samples_per_second=opt_rate,
             eval_stage=self.eval_stage,eval_target=self.eval_target,eval_collected=self.eval_collected,eval_groups=self.eval_groups,
             fixed_evaluation_cache=dict(enabled=self.fixed_cache is not None,fresh=self.fixed_fresh,reused=self.fixed_reused),worker_stall_seconds=self.args.worker_stall_seconds,worker_restarts=self.retired_restarts+sum(w.restarts for w in self.workers),
             tf32=self.args.tf32 and self.device=="cuda",gpu=gpu,minibatch=self.args.minibatch,epochs=self.args.epochs,amp=self.args.amp and self.device=="cuda",
             loss=self.last_loss,inference=self.inference.stats() if self.inference else {"mode":"local"},architecture=self.architecture,kl=opt.last_kl if opt else None,clip_fraction=opt.last_clip if opt else None,ppo_epochs=opt.last_epochs if opt else 0,optimizer_restored=self.optimizer_restored,policy_version=self.policy_version,prefetch_pending=len(self.prefetch_indices),
             prefetch_used=self.prefetch_used,prefetch_replayed=self.prefetch_replayed,human_learning=self.human_learning,search_learning=self.search_learning,
             entropy=opt.last_entropy if opt else None,critic_mae=opt.last_critic_mae if opt else None,
             critic_explained_variance=opt.last_explained_variance if opt else None,worker_states=worker_states,performance=perf))
    def pause_if_needed(self):
        self.check_deadline()
        request=self.root/".play-pause"
        token=None
        try:
            t=request.read_text().strip()
            if time.time()-request.stat().st_mtime<15 and len(t)==32 and all(c in "0123456789abcdef" for c in t):token=t
        except OSError:pass
        if token is None:
            self.resource_tick()
            self.telemetry()
            return
        started=time.monotonic()
        for w in self.workers:w.pause()
        old_phase=self.phase;self.set_phase("paused")
        try:
            from torch_policy import atomic
            # Snapshot of the last fully committed optimizer update, not half-computed gradients.
            atomic(self.run/"paused-policy.bin",self.last_model.read_bytes())
            save(self.root/".play-pause-ack.json",dict(token=token,run=self.run.name,phase="parallel",ppo_games=self.games))
            self.telemetry(True)
            while True:
                try:
                    if request.read_text().strip()!=token or time.time()-request.stat().st_mtime>=15:break
                except OSError:break
                # Browser graphics and stopped JVMs still occupy RAM.
                now=time.monotonic()
                if now-self.last_memory_check>=.5:self.memory_tick(now)
                self.telemetry();time.sleep(.15)
        finally:
            delta=time.monotonic()-started;self.paused_time+=delta;self.deadline+=delta
            for w in self.workers:w.resume()
            self.set_phase(old_phase)
            self.telemetry(True)

    def setup(self):
        classpath_file=self.run/"classpath.txt"
        subprocess.run([self.args.gradle,"--no-daemon","--project-dir",str(HERE/"desktop-build"),
            "-PantiyoyRoot="+str(REPO),"-PworkerClasspathFile="+str(classpath_file),"writeNeuralClasspath"],check=True,cwd=REPO)
        cp=classpath_file.read_text().strip()
        java=(self.run/"worker-java.txt").read_text().strip()
        if not Path(java).is_file() or not os.access(java,os.X_OK):
            raise RuntimeError("Gradle Java toolchain executable is missing: "+java)
        native_dir=native_bootstrap.prepare(cp,self.run/"native-lwjgl")
        print(f"Worker JDK: {java}; LWJGL: {native_dir or 'platform loader'}",flush=True)
        if self.args.fixed_cache:
            try:
                effective_suite=benchmark.suite_id(int(os.environ.get("NEURAL_BENCHMARK_GAMES","48")),
                                                     int(os.environ.get("NEURAL_BENCHMARK_ROUNDS","120")))
                if effective_suite!=self.config["benchmark_id"]:raise ValueError("Fixed benchmark environment mismatch")
                fingerprint=fixed_evaluation.runtime_fingerprint(cp,java,REPO/"assets",HERE,self.device,self.args)
                self.fixed_cache=fixed_evaluation.Cache(self.root,fingerprint)
                print("FIXED EVALUATION CACHE",fingerprint[:12],flush=True)
            except (OSError,ValueError,RuntimeError,subprocess.SubprocessError) as exc:
                print("Fixed evaluation cache unavailable; all matches will be played:",exc,file=sys.stderr,flush=True)
        env=os.environ.copy()
        env.pop("NEURAL_INFERENCE_SOCKET",None)
        if self.args.inference=="batched":
            from batched_inference import InferenceServer
            self.inference=InferenceServer(self.device,max_batch=min(self.max_workers,self.control["inference_batch"] or self.args.inference_batch or self.max_workers),delay_ms=self.args.inference_wait_ms)
            env["NEURAL_INFERENCE_SOCKET"]=self.inference.path
        # Browser control lease is handled by this coordinator rather than each isolated JVM.
        initial=min(self.max_workers,resources.worker_capacity(self.worker_ceiling,memory_mib(),heap_mib(self.args.worker_heap),self.guard.reserve,"intensive",self.max_workers))
        self.memory_tick(time.monotonic())
        # Avoid simultaneous JVM initialization spikes; the normal live
        # pool grows one worker at a time after the optimizer is initialized.
        initial=min(initial,self.guard.limit,2)
        print(f"PARALLEL TRAIN device={self.device} workers={initial}/{self.max_workers} heap={self.args.worker_heap}",flush=True)
        factory=lambda i:Worker(i,self.run,cp,self.config,self.args.worker_heap,env,java,native_dir,self.args.worker_stall_seconds)
        for i in range(initial):
            self.workers.append(factory(i))
        self.peak_pool=len(self.workers)
        deadline=time.monotonic()+120
        while not all((w.path/"ready.json").is_file() for w in self.workers):
            for w in self.workers:w.check()
            if time.monotonic()>deadline:raise TimeoutError("Game workers did not initialize")
            self.memory_tick(time.monotonic());self.pause_if_needed();time.sleep(.12)
        for w in self.workers:
            if read(w.path/"ready.json",{}).get("protocol")!=2:raise ValueError("Worker protocol mismatch")
            w.ready=True
        self.last_model=self.run/"workers/0/start-ayn4.bin"
        self.reference=self.run/"workers/0/reference-ayn4.bin"
        self.initial=self.run/"workers/0/initial-ayn4.bin"
        self.optimizer=self.opt_cls(self.last_model,self.device,self.args.minibatch,self.args.epochs,self.args.amp,self.config["seed"])
        # Experiments never inherit another lineage's Adam state.
        if not self.config.get("experiment"):
            try:self.optimizer_restored=self.optimizer.restore(self.run/"start-optimizer.pt" if self.league else self.root/"torch-optimizer.pt",self.digest(self.last_model))
            except Exception as exc:print("Ignoring incompatible optimizer state:",exc,flush=True)
        if self.autonomous:self.optimizer.entropy_coefficient=self.league["entropy"]
        self.frozen=self.run/"frozen-ayn4.bin";shutil.copyfile(self.last_model,self.frozen)
        self.progress()
        self.worker_factory=factory
        self.telemetry(True)

    def progress(self):
        checkpoint_commit.publish(self.run,self.optimizer,dict(teacher_games=self.warmup,ppo_games=self.games,teacher_samples=0,
                 ppo_samples=self.total_samples,optimized_samples=self.optimized_samples,rollout_packets=len(self.rollout_packets),seed=self.config["seed"],backend=self.device,policy_version=self.policy_version,human_learning=self.human_learning,search_learning=self.search_learning,human_replay_schedule=self.human_schedule,training_scenarios=dict(self.training_scenarios),training_opponents=dict(self.training_opponents),training_curriculum=dict(self.training_curriculum),training_matchups=self.training_matchups.snapshot()),save)
        self.last_model=self.run/"progress-policy.bin"

    def matches(self,stage,indices,actor,frozen,frozen_by_index=None,next_indices=(),next_mapping=None):
        self.set_phase("rollout" if stage<2 else "evaluation")
        self.eval_groups=[]
        indices=list(indices);current=set(indices)
        if stage>=2:self.eval_stage=stage;self.eval_target=len(indices);self.eval_collected=0
        if self.prefetch_indices and (stage!=1 or not self.prefetch_indices.issubset(current)):
            raise ValueError("Prefetch crossed an evaluation boundary")
        previous=set(self.prefetch_indices)
        jobs=collections.deque(k for k in indices if k not in previous)
        results=[];next_jobs=collections.deque(next_indices);new_prefetch=set()
        mapping=frozen_by_index or {};next_mapping=next_mapping or {};model_ids={}
        for path in dict.fromkeys([actor,frozen,*mapping.values(),*next_mapping.values()]):
            sha=self.digest(path);model_ids[path]=sha
            if self.inference:self.inference.register(path,sha)
        if stage<2:
            free=shutil.disk_usage(self.run).free
            if free<1024*1048576:raise RuntimeError("Less than 1 GiB free disk space for rollout files")
            disk_limit=min(self.args.rollout_max_mib*1048576,free-512*1048576)
            self.rollout_target=len(indices);self.rollout_collected=0;self.rollout_bytes=0;disk_free=free;disk_checked=0.
        else:disk_limit=0
        drained=False;prefetch_actor=None;prefetch_frozen=None;prefetch_limit=min(self.max_workers,max(0,len(indices)//4))
        # Immutable checkpoint copies survive progress-policy.bin replacement. They are
        # retained only until every prefetched match has returned/replayed.
        old_paths=self.prefetch_paths;self.prefetch_paths=[]
        def dispatch(w,k,a,opponent,version):
            self.serial+=1
            w.dispatch(dict(id=str(self.serial),stage=stage,index=k,actor=str(a),frozen=str(opponent),
                            actor_id=model_ids[a],frozen_id=model_ids[opponent],policy_version=version,
                            ppo_games=self.games,match_total=self.settings["games"] if stage==1 else self.settings["teacher_games"] if stage==0 else len(indices)))
        def accept(result):
            results.append(result);self.n_results+=1;self.metrics.result(stage,result.get("samples",0))
            for k in ("decisions","spatial_decisions","executed_actions","invalid_actions","neural_end_turns","safety_stops"):
                self.totals[k]+=result[k]
            self.totals["forced_decisions"]+=result.get("forced_decisions",0)
            if result.get("remote_inference") is True:self.totals["weightless_matches"]+=1
            if stage<2:
                self.events.update(result["events"])
                self.training_scenarios[f'{result.get("map_size",0)}:{result.get("factions",0)}']+=1
                self.training_opponents[str(result.get("opponent_difficulty",-1))]+=1
                self.training_curriculum[result.get("curriculum","standard")]+=1
                if stage==1:self.training_matchups.add(result)
                self.totals["teacher_turns" if stage==0 else "ppo_turns"]+=result["turns"]
                self.rollout_collected=len(results)
                self.rollout_bytes+=sum(path.stat().st_size for path,_ in result["paths"])
            else:
                if stage<11:self.completed_evals+=1
                self.eval_collected+=1
                # Preserve even an interrupted validation, without treating partial
                # results as eligible for selection or promotion.
                if stage<11:save(self.run/"evaluation-current.json",dict(stage=stage,ppo_games=self.games,sha256=model_ids[actor],
                     target=len(indices),collected=len(results),complete=len(results)==len(indices),
                     metrics=merge_metrics([r["metrics"] for r in results]),scenarios=scenario_metrics(results)))
        while jobs or previous or any(w.job is not None and w.job["index"] in current for w in self.workers):
            self.pause_if_needed();now=time.monotonic()
            if now-self.last_memory_check>=.5:
                self.memory_tick(now)
            if stage<2 and now-disk_checked>=.5:
                disk_checked=now;disk_free=shutil.disk_usage(self.run).free
            for w in self.workers:
                if not getattr(w,"ready",True) or getattr(w,"retiring_since",None) is not None:continue
                # A lookahead match belongs to the NEXT call. It may keep running while
                # the optimizer is working, but cannot enter the current rollout.
                result=w.poll() if w.job is None or w.job["index"] in current else None
                if result:
                    index=result["index"];version=result["policy_version"]
                    if index in previous:
                        previous.remove(index)
                        if version!=self.policy_version-1:raise ValueError("Prefetch policy lag exceeded")
                        # Sample actual behavior likelihoods before accepting stale experience.
                        kl=self.optimizer.behavior_kl(result["paths"])
                        if kl is None or kl>.012:
                            for path,_ in result["paths"]:path.unlink(missing_ok=True)
                            jobs.appendleft(index);self.prefetch_replayed+=1
                        else:
                            self.prefetch_used+=1;accept(result)
                    else:
                        if version!=self.policy_version:raise ValueError("Unexpected rollout policy version")
                        accept(result)
                if stage<2 and jobs and not previous and not self.prefetch_indices and (self.rollout_bytes>=disk_limit or disk_free<512*1048576):
                    if results or any(x.job is not None for x in self.workers):
                        jobs.clear();drained=True;next_jobs.clear()
                    else:raise RuntimeError("Not enough disk space for a rollout")
                if stage<2 and disk_free<512*1048576 and jobs and self.prefetch_indices:
                    raise RuntimeError("Insufficient disk space for pipelined rollout; committed checkpoint retained")
                if not self.can_dispatch(w):continue
                if self.available_memory<512 and any(x.job is not None for x in self.workers):continue
                if jobs:
                    k=jobs.popleft();dispatch(w,k,actor,mapping.get(k,frozen),self.policy_version)
                elif (stage==1 and next_jobs and not drained and len(new_prefetch)<prefetch_limit
                      and self.args.async_rollout and not previous and self.rollout_bytes<disk_limit*.75 and disk_free>=1024*1048576
                      and any(x.job is not None and x.job["index"] in current for x in self.workers)):
                    if prefetch_actor is None:
                        prefetch_actor=self.run/f"pipeline-{self.policy_version}-actor.bin"
                        prefetch_frozen=self.run/f"pipeline-{self.policy_version}-frozen.bin"
                        for src,dst in ((actor,prefetch_actor),(frozen,prefetch_frozen)):
                            shutil.copyfile(src,dst);model_ids[dst]=model_ids[src];self.prefetch_paths.append(dst)
                    k=next_jobs.popleft();new_prefetch.add(k)
                    dispatch(w,k,prefetch_actor,next_mapping.get(k,prefetch_frozen),self.policy_version)
            self.peak_workers=max(self.peak_workers,sum(w.job is not None for w in self.workers))
            self.telemetry();time.sleep(.012)
        for path in old_paths:path.unlink(missing_ok=True)
        self.prefetch_indices=new_prefetch
        return sorted(results,key=lambda r:r["index"])

    def opponent_mapping(self,stage,indices):
        mapping={};opponents={}
        if stage==1 and self.league:
            pool=self.league["pool"]
            war=next((x for x in pool if x["sha256"]==self.league.get("war_opponent")),None)
            slots=evolution.historical_slots(indices,len(pool)) if self.autonomous else resources.opponent_slots(indices,len(pool))
            for k,slot in slots.items():
                opponent=war if k%8==1 and war else pool[slot-1] if slot else None
                if opponent:
                    path=self.root/opponent["path"]
                    if path not in opponents:
                        if self.digest(path)!=opponent["sha256"]:raise ValueError("League opponent changed")
                        opponents[path]=opponent["sha256"]
                    mapping[k]=path
        return mapping,opponents

    def update_human_replay(self,data,start,actual):
        games,fingerprint=human_replay.corpus(human_replay.manifests(self.root))
        at=self.human_ppo_offset+start+actual
        next_at=human_replay.next_due(self.human_schedule)
        if not games:
            self.human_learning=dict(status="no_eligible_wins",accepted=False,games=0,samples=0)
            return
        if not human_replay.due(self.human_schedule,fingerprint,at):
            # Keep the actual last attempt's metrics in a running cycle;
            # a restarted cycle reports the persisted cooling-down state.
            if self.human_learning.get("attempted_at_ppo_games")!=self.human_schedule["at_ppo_games"]:
                self.human_learning=dict(status="cooldown",accepted=False,games=0,samples=0)
            self.human_learning.update(eligible_games=len(games),next_attempt_after_ppo_games=next_at,
                                      retry_in_ppo_games=max(0,next_at-at))
            return
        try:
            self.human_learning=human_replay.improve(self.optimizer,self.root,data,self.config["seed"]+start,
                                                     self.pause_if_needed,rows=games,
                                                     rotation=self.human_schedule["attempts"] if self.human_schedule else 0,
                                                     prefer_newest=not self.human_schedule or self.human_schedule["fingerprint"]!=fingerprint)
        except (OSError,ValueError,RuntimeError) as exc:
            self.human_learning=dict(status="error",accepted=False,games=0,samples=0)
            print("Human replay skipped safely:",exc,flush=True)
        if self.human_learning["status"]=="not_enough_ppo_anchors":
            # No adaptation was attempted. Retry once a real PPO packet has
            # enough examples; do not burn the cross-cycle cooldown.
            return
        self.human_schedule=human_replay.attempted(self.human_schedule,fingerprint,at)
        self.human_learning.update(attempted_at_ppo_games=at,attempts=self.human_schedule["attempts"],
                                  next_attempt_after_ppo_games=human_replay.next_due(self.human_schedule),
                                  retry_in_ppo_games=human_replay.REUSE_INTERVAL_PPO_GAMES)
        self.human_history.append(dict(self.human_learning,after_ppo_games=start+actual,policy_version=self.policy_version+1))
        # Metrics and the scheduler become authoritative only when the
        # corresponding PPO packet is published.
        print("HUMAN REPLAY",json.dumps(self.human_learning),flush=True)

    def update_search_distill(self,data,start,actual):
        # Post-PPO immutable policy versus itself. No search action is a PPO sample.
        original=self.run/"search-teacher-policy.bin"
        candidate=self.run/"search-distilled-proposal.bin"
        self.search_learning=dict(status="collecting",accepted=False,samples=0,after_ppo_games=start+actual)
        base_sha=self.optimizer.model.export(original)
        results=[]
        try:
            self.telemetry(True)
            results=self.matches(11,range(search_distill.TEACHER_GAMES),original,original)
            self.search_learning.update(status="optimizing")
            self.set_phase("optimization");self.telemetry(True)
            def approve(info):
                self.optimizer.model.export(candidate)
                self.search_learning=dict(info,status="checking_duel",accepted=False,after_ppo_games=start+actual)
                self.telemetry(True)
                duels=self.matches(12,range(search_distill.DUEL_GAMES),candidate,original)
                info["duel"]=search_distill.duel_accept(duels)
                return info["duel"]["accepted"]
            self.search_learning=search_distill.improve(self.optimizer,data,results,
                self.config["seed"]+start,self.pause_if_needed,approve)
            self.search_learning["after_ppo_games"]=start+actual
            self.search_learning["base_sha256"]=base_sha
            self.search_learning["result_sha256"]=self.digest(candidate) if self.search_learning["accepted"] else base_sha
            print("SEARCH DISTILL",json.dumps(self.search_learning),flush=True)
        finally:
            for result in results:
                for path in result["search_paths"]:path.unlink(missing_ok=True)
            original.unlink(missing_ok=True);candidate.unlink(missing_ok=True)
            self.set_phase("optimization")

    def update(self,stage,start,count):
        from torch_policy import Rollouts
        tune=stage==1 and bool(self.tune_levels) and count>=self.max_workers
        tune_revision=self.control["revision"]
        if tune:self.active_workers=self.tune_levels[0]
        began=time.monotonic();paused_before=self.paused_time
        frozen=self.frozen
        mapping,opponents=self.opponent_mapping(stage,range(start,start+count))
        # One-packet lookahead only between validation checkpoints; no stale eval jobs.
        total=self.settings["games"];boundary=max(8,self.args.rollout_games,total//16*4)
        limit=min(total,((start//boundary)+1)*boundary)
        next_indices=range(start+count,min(limit,start+count+self.args.rollout_games)) if stage==1 and not tune else range(0)
        next_mapping,_=self.opponent_mapping(stage,next_indices)
        results=self.matches(stage,range(start,start+count),self.last_model,frozen,mapping,next_indices,next_mapping)
        actual=len(results)
        if actual<=0:raise ValueError("Empty rollout packet")
        if [r["index"] for r in results]!=list(range(start,start+actual)):raise ValueError("Noncontiguous rollout packet")
        for r in results:
            k=r["index"]
            if (self.autonomous or k%4==1) and k in mapping:self.opponent_rollouts[opponents[mapping[k]]]+=1
        if tune and self.tune_levels and self.control["revision"]==tune_revision:
            elapsed=max(.001,time.monotonic()-began-(self.paused_time-paused_before))
            self.tune_rates[str(self.active_workers)]=round(sum(x["decisions"] for x in results)/elapsed,2)
            self.tune_levels.pop(0)
            if not self.tune_levels:
                self.active_workers=int(max(self.tune_rates,key=self.tune_rates.get))
                print("AUTOTUNE",self.tune_rates,"selected",self.active_workers,flush=True)
        paths=[p for result in results for p in result["paths"]]
        data=Rollouts(paths)
        if data.total!=sum(result["samples"] for result in results):raise ValueError("Rollout sample count mismatch")
        self.optimization_target=data.total*self.args.epochs;self.optimization_samples=0;self.optimization_steps=0
        self.optimizer.last_optimized=0;self.optimizer.last_steps=0
        self.optimization_base_seconds=self.metrics.snapshot()["phase_durations"].get("optimization",0.)
        self.set_phase("optimization");self.telemetry(True)
        try:
            samples=self.optimizer.train(data,self.pause_if_needed)
            if stage==1 and not self.autonomous and self.settings["rules"]=="classic" and not self.settings["fog"] and not self.settings["diplomacy"]:
                self.update_human_replay(data,start,actual)
            if stage==0:self.warmup+=actual
            else:self.games+=actual
            self.samples+=samples;self.total_samples+=samples;self.last_loss=self.optimizer.last_loss
            self.optimized_samples+=self.optimizer.last_optimized if samples else 0
            self.rollout_packets.append(dict(stage=stage,start=start,planned=count,games=actual,samples=samples,
                                             optimized=self.optimizer.last_optimized if samples else 0,mib=round(self.rollout_bytes/1048576,2)))
            self.optimization_samples=self.optimizer.last_optimized;self.optimization_steps=self.optimizer.last_steps;self.optimization_target=0
            self.last_packet_mib=round(self.rollout_bytes/1048576,1);self.rollout_bytes=0
            self.policy_version+=1
            self.progress()
            save(self.run/"human-learning.json",{"rows":self.human_history})
            self.learning_metrics.append(dict(ppo_games=self.games,teacher_games=self.warmup,policy_version=self.policy_version,
                 model_sha256=self.digest(self.last_model),entropy=self.optimizer.last_entropy,critic_mae=self.optimizer.last_critic_mae,
                 critic_explained_variance=self.optimizer.last_explained_variance,kl=self.optimizer.last_kl,clip_fraction=self.optimizer.last_clip,
                 samples=samples,lagged_matches=sum(r["policy_version"]<self.policy_version-1 for r in results)))
            save(self.run/"ppo-metrics.json",{"rows":self.learning_metrics})
            # Commit completed PPO before starting potentially slow search matches.
            # If interrupted, the last real PPO packet is already recoverable.
            if stage==1 and self.games==self.settings["games"] and self.settings["search_distill"]:
                self.update_search_distill(data,start,actual)
                if self.search_learning["accepted"]:self.policy_version+=1
                self.progress()
            # The self-play opponent remains frozen within the entire packet.
            # With the historical 4-game configuration, retain the 8-game cadence.
            if stage==1 and (self.args.rollout_games>=8 or self.games//8!=start//8):shutil.copyfile(self.last_model,self.frozen)
            self.telemetry(True)
            print(f"PARALLEL PPO games={self.games} warmup={self.warmup} packet={actual}/{count} samples={self.samples} loss={self.last_loss}",flush=True)
        finally:
            data.close()

    def evaluation_cost(self,stage,index):
        # Same map and seat schedule as NeuralTrainingLauncher.createMatch.
        # Large, expensive scenarios go first; original seed/index never changes.
        k=index//2;fixed=stage>=7
        maps=(1,2,4) if fixed else self.settings["maps"]
        factions=(2,4,6) if fixed else self.settings["factions"]
        n=2 if stage in (6,10) else factions[(k//len(maps)+k)%len(factions)]
        return maps[k%len(maps)]*n*(2 if stage in (6,10) else 1)

    def evaluate_many(self,tasks):
        """Schedule independent immutable evaluations in one queue, without barriers.
        Each task is (stage, count, actor, frozen). Preserve exact match populations.
        """
        if self.prefetch_indices or any(w.job is not None for w in self.workers):
            raise ValueError("Evaluation crossed a training boundary")
        if not tasks:return []
        self.set_phase("evaluation")
        tasks=[(stage,count,actor,frozen or self.frozen) for stage,count,actor,frozen in tasks]
        model_ids={path:self.digest(path) for path in dict.fromkeys(p for t in tasks for p in t[2:])}
        self.eval_stage=tasks[0][0] if len(tasks)==1 else None
        self.eval_target=sum(t[1] for t in tasks);self.eval_collected=0
        self.eval_groups=[dict(id=i,stage=stage,target=count,collected=0,reused=0,sha256=model_ids[actor])
                          for i,(stage,count,actor,_) in enumerate(tasks)]
        results=[{} for _ in tasks];partials={}
        # Only the historical fixed suite may skip already measured matches.
        # Fresh held-out games and direct duels are never taken from this cache.
        cache=getattr(self,"fixed_cache",None)
        suite=getattr(self,"config",{}).get("benchmark_id")
        series=[];shared={};sources=[set() for _ in tasks]
        for group,(stage,count,actor,_) in enumerate(tasks):
            sha=model_ids[actor]
            key=(sha,count)
            entry=None
            if cache and fixed_evaluation.eligible(stage,count,suite):
                if key not in shared:shared[key]=cache.series(stage,count,suite,sha)
                entry=shared[key]
            series.append(entry)
            if entry:
                for index,item in entry.rows.items():
                    results[group][index]=item["row"]
                    sources[group].add(item["run"])
                reused=len(results[group])
                self.eval_groups[group]["collected"]=self.eval_groups[group]["reused"]=reused
                self.eval_collected+=reused;self.fixed_reused+=reused
        pending=collections.deque(sorted(((i,k) for i,t in enumerate(tasks) for k in range(t[1]) if k not in results[i]),
            key=lambda item:(-self.evaluation_cost(tasks[item[0]][0],item[1]),item[0],item[1])))
        if self.inference:
            # Cache-only groups require no GPU model allocation.
            for path in dict.fromkeys(p for i in sorted({i for i,_ in pending}) for p in tasks[i][2:]):
                self.inference.register(path,model_ids[path])
        # Rollout autotuning is not necessarily optimal for evaluation. Use all already
        # allocated workers here, still obeying the RAM admission guard.
        def persist(group):
            stage,count,actor,_=tasks[group]
            rows=[r for _,r in sorted(results[group].items())]
            if not rows:return
            partial=dict(stage=stage,ppo_games=self.games,sha256=model_ids[actor],target=count,
                          collected=len(rows),complete=len(rows)==count,reused=self.eval_groups[group]["reused"],
                          source_runs=sorted(sources[group]),metrics=merge_metrics([r["metrics"] for r in rows]),
                          scenarios=scenario_metrics(rows))
            partials[group]=partial
            save(self.run/"evaluation-current.json",partial)
            # Multiple concurrent stages (even different actors of the same stage)
            # retain independent partial metrics in the export.
            save(self.run/"evaluation-batches.json",dict(groups=[dict(g,**{k:partials[g["id"]][k] for k in ("metrics","scenarios","source_runs")}) if g["id"] in partials else dict(g) for g in self.eval_groups]))
        for group,rows in enumerate(results):
            if rows:persist(group)
        self.telemetry(True)
        while pending or any(w.job is not None for w in self.workers):
            self.pause_if_needed();now=time.monotonic()
            if now-self.last_memory_check>=.5:
                self.memory_tick(now)
            for w in self.workers:
                if not getattr(w,"ready",True) or getattr(w,"retiring_since",None) is not None:continue
                result=w.poll()
                if result:
                    group=result["eval_group"];index=result["index"]
                    if type(group) is not int or not 0<=group<len(tasks) or index in results[group] or not 0<=index<tasks[group][1]:
                        raise ValueError("Duplicate or unknown evaluation result")
                    if result["stage"]!=tasks[group][0] or result["policy_version"]!=self.policy_version or result["metrics"]["matches"]!=1:
                        raise ValueError("Evaluation identity mismatch")
                    if fixed_evaluation.eligible(tasks[group][0],tasks[group][1],suite):
                        self.fixed_fresh+=1
                    if series[group]:
                        series[group].store(result,self.run.name)
                    results[group][index]=result;self.n_results+=1;self.completed_evals+=1;self.eval_collected+=1
                    self.eval_groups[group]["collected"]+=1;self.metrics.result(result["stage"])
                    for k in ("decisions","spatial_decisions","executed_actions","invalid_actions","neural_end_turns","safety_stops"):
                        self.totals[k]+=result[k]
                    self.totals["forced_decisions"]+=result.get("forced_decisions",0)
                    if result.get("remote_inference") is True:self.totals["weightless_matches"]+=1
                    persist(group)
                if not pending or not self.can_dispatch(w,evaluation=True):continue
                if self.available_memory<512 and any(x.job is not None for x in self.workers):continue
                group,index=pending.popleft();stage,count,actor,frozen=tasks[group]
                self.serial+=1
                w.dispatch(dict(id=str(self.serial),stage=stage,index=index,actor=str(actor),frozen=str(frozen),
                    actor_id=model_ids[actor],frozen_id=model_ids[frozen],policy_version=self.policy_version,
                    ppo_games=self.games,match_total=count,eval_group=group))
            self.peak_workers=max(self.peak_workers,sum(w.job is not None for w in self.workers))
            self.telemetry();time.sleep(.012)
        output=[]
        for group,(stage,count,actor,_) in enumerate(tasks):
            if len(results[group])!=count:raise ValueError("Incomplete evaluation")
            rows=[r for _,r in sorted(results[group].items())]
            m=merge_metrics([r["metrics"] for r in rows]);m["scenarios"]=scenario_metrics(rows)
            self.eval_history.append(dict(stage=stage,ppo_games=self.games,sha256=model_ids[actor],
                 reused=self.eval_groups[group]["reused"],source_runs=sorted(sources[group]),metrics=m));output.append(m)
        save(self.run/"evaluations.json",{"rows":self.eval_history})
        self.telemetry(True)
        return output

    def evaluate(self,stage,count,actor,frozen=None):
        return self.evaluate_many([(stage,count,actor,frozen)])[0]

    def run_cycle(self):
        from torch_policy import read_model
        import numpy as np
        self.setup()
        # Preserve validation boundaries and fixed seeds; learner is frozen within each complete rollout.
        while self.warmup<self.settings["teacher_games"]:
            self.update(0,self.warmup,min(self.args.rollout_games,self.settings["teacher_games"]-self.warmup))
        imitation=self.run/"imitation-ayn4.bin";shutil.copyfile(self.last_model,imitation);shutil.copyfile(self.last_model,self.frozen)
        total=self.settings["games"];checkpoint=max(8,self.args.rollout_games,total//16*4)
        # In a league the historical and independent held-out gates remain full-size.
        # All intermediate candidates use the same paired screen, not a mixture
        # of different sample populations. Preserve map/faction coverage where possible.
        validation_games=self.settings["validation"]
        if self.league:validation_games=min(validation_games,max(24,2*len(self.settings["maps"])*len(self.settings["factions"])))
        validations=[];best=-math.inf;selected_at=0;selected=self.run/"neural-policy.bin"
        checkpoints=[];shortlist=[];league_matches=[]
        if self.league:(self.run/"checkpoints").mkdir(exist_ok=True)
        while self.games<total:
            self.update(1,self.games,resources.next_rollout(self.games,total,checkpoint,self.args.rollout_games))
            if self.games%checkpoint==0 or self.games==total:
                m=self.evaluate(2,validation_games,self.last_model)
                validations.append(dict(ppo_games=self.games,metrics=m,sha256=self.digest(self.last_model)))
                save(self.run/"validation.json",{"rows":validations})
                score=evolution.strength(evolution.metrics(m,validation_games)) if self.autonomous else objective(m)
                if self.league:
                    path=self.run/"checkpoints"/("at-%d.bin"%self.games)
                    shutil.copyfile(self.last_model,path)
                    self.optimizer.save(path.with_suffix(".pt"),self.digest(path))
                    checkpoints.append(dict(ppo_games=self.games,sha256=self.digest(path),path=path,metrics=(evolution.metrics if self.autonomous else benchmark.summary)(m,validation_games),objective=score))
                if score>best:
                    best=score;selected_at=self.games
                    shutil.copyfile(self.last_model,selected)
                    self.optimizer.save(self.run/"selected-optimizer.pt",self.digest(selected))
        test=self.settings["test"]
        suite=self.config["benchmark_id"]
        count=int(suite.split("-p")[1].split("-r")[0])
        archives=[];archive_paths=[]
        for a in self.config.get("benchmark_archive",[]):
            path=self.root/a["path"]
            if self.digest(path)!=a["sha256"]:raise ValueError("Historical checkpoint changed")
            archive_paths.append((a,path))
        reference_tasks=[(8,count,self.reference,None)]+[(9,count,path,None) for _,path in archive_paths]
        league_tasks=[];league_opponents=[];picked=[]
        if self.league:
            branch=self.league["branch"]
            if self.autonomous:
                viable=[x for x in checkpoints if x["objective"]>=max(y["objective"] for y in checkpoints)-.12]
                rankings=[sorted(checkpoints,key=lambda x:x["objective"],reverse=True),
                    sorted(viable,key=lambda x:evolution.novelty(x["metrics"],self.league["archive"]),reverse=True),
                    list(reversed(checkpoints)),sorted(checkpoints,key=lambda x:x["metrics"]["actual_win_rate"],reverse=True)]
            else:
                rankings=[sorted(checkpoints,key=lambda x:x["objective"],reverse=True),
                          sorted(checkpoints,key=lambda x:league.branch_score(x["metrics"],branch),reverse=True),
                          sorted(checkpoints,key=lambda x:x["metrics"]["quality"]+.4*x["metrics"]["defense"],reverse=True),
                          list(reversed(checkpoints))]
            picked=[];seen=set()
            for rank in rankings:
                for x in rank:
                    if x["sha256"] not in seen:
                        picked.append(x);seen.add(x["sha256"]);break
                if len(picked)>=self.league["shortlist"]:break
        candidate_tasks=[(7,count,x["path"],None) for x in picked] if self.league else [(7,count,selected,None)]
        fixed_results=self.evaluate_many(reference_tasks+candidate_tasks)
        fixed_r=fixed_results[0]
        archives=[dict(sha256=a["sha256"],metrics=m) for (a,_),m in zip(archive_paths,fixed_results[1:len(reference_tasks)])]
        if self.league:
            index=read(self.root/"benchmarks"/suite/"index.json")
            for x,m in zip(picked,fixed_results[len(reference_tasks):]):
                _,_,gate=(evolution.evaluate if self.autonomous else benchmark.evaluate)(dict(benchmark_id=suite,fixed_candidate=m,fixed_reference=fixed_r,fixed_archive=archives),
                    index,suite,x["sha256"],self.config["champion_sha256"],self.run.name,True,False,[a["sha256"] for a in archives])
                v=gate["fixed_candidate"]
                tolerances=evolution.FLOORS if self.autonomous else benchmark.TOLERANCE
                gap=sum(max(0,f-v[k])/tolerances[k] for k,f in gate["fixed_floors"].items())
                if self.autonomous:
                    score=evolution.strength(v)
                    gap+=max(0,evolution.strength(gate["fixed_reference"])-.05-score)/.05
                else:
                    score=league.branch_score(v,branch)
                    gap+=max(0,benchmark.scores(gate["fixed_reference"])["overall"]-.035-benchmark.scores(v)["overall"])/.035
                row=dict(ppo_games=x["ppo_games"],sha256=x["sha256"],fixed_metrics=v,fixed_pass=gate["fixed_pass"],fixed_gate=gate["fixed_gate"],gap=gap,score=score)
                shortlist.append(row);x["rank"]=(row["fixed_pass"],-gap,row["score"],evolution.novelty(v,self.league["archive"]) if self.autonomous else 0);x["fixed_raw"]=m
            chosen=max(picked,key=lambda x:x["rank"])
            selected_at=chosen["ppo_games"];fixed_c=chosen["fixed_raw"]
            shutil.copyfile(chosen["path"],selected)
            shutil.copyfile(chosen["path"].with_suffix(".pt"),self.run/"selected-optimizer.pt")
            for row in shortlist:row["selected"]=row["sha256"]==chosen["sha256"]
            for opponent in self.league["pool"]:
                if opponent["sha256"]==chosen["sha256"]:continue
                path=self.root/opponent["path"]
                if self.digest(path)!=opponent["sha256"]:raise ValueError("League opponent changed")
                league_tasks.append((10,self.league["games"],selected,path));league_opponents.append(opponent["sha256"])
        else:fixed_c=fixed_results[-1]
        # Random-initial diagnostic is not a promotion criterion. In league mode
        # run it once every four cycles, not at every branch switch.
        random_baseline=not self.league or self.league.get("random_baseline",True)
        evaluated=self.evaluate_many(league_tasks+[(3,test,selected,None),(5,test,self.reference,None),(6,test,selected,self.reference)]
                                     +([(4,test,self.initial,None)] if random_baseline else []))
        for opponent,m in zip(league_opponents,evaluated[:len(league_tasks)]):
            benchmark.summary(m,self.league["games"])
            league_matches.append(dict(opponent=opponent,wins=m["wins_by_territory"],losses=m["opponent_wins"],ties=m["ties"]))
        heldout,ref,duel,*diagnostic=evaluated[len(league_tasks):]
        random=diagnostic[0] if diagnostic else None
        version,width,weights=read_model(selected);_,_,initial_weights=read_model(imitation)
        distance=float(np.linalg.norm(weights-initial_weights))
        if self.total_samples<100 or distance<=1e-5 or self.totals["spatial_decisions"]<=0 or self.totals["executed_actions"]<=0 or self.totals["invalid_actions"]:
            raise ValueError("No verified learned PPO checkpoint")
        report=dict(format=6,model_format=version,model_width=width,parameters=len(weights),inputs=896,backend=self.device,parallel_workers=self.peak_pool,
            peak_parallel_workers=self.peak_workers,optimizer_restored=self.optimizer_restored,training_events=dict(self.events),
            profile_name=self.settings["name"],rules=self.settings["rules"],diplomacy=self.settings["diplomacy"],fog=self.settings["fog"],
            seed=81278123,teacher_games=self.warmup,ppo_games=self.games,teacher_turns=self.totals["teacher_turns"],ppo_turns=self.totals["ppo_turns"],
            teacher_samples=0,ppo_samples=self.total_samples,all_decisions=self.totals["decisions"],weightless_matches=self.totals["weightless_matches"],
            **{k:self.totals[k] for k in ("spatial_decisions","executed_actions","invalid_actions","neural_end_turns","safety_stops")},
            selected_after_ppo_games=selected_at,selected_distance_from_imitation=distance,validation=validations,
            heldout_trained=heldout,heldout_random=random,heldout_imitation=ref,heldout_reference=ref,head_to_head=duel,
            benchmark_id=suite,fixed_candidate=fixed_c,fixed_reference=fixed_r,fixed_archive=archives,
            evaluation_plan=dict(validation_screen_games=validation_games,validation_requested=self.settings["validation"],random_baseline_evaluated=random_baseline,random_baseline_skipped_matches=0 if random_baseline else test,
                fixed_cache_enabled=self.fixed_cache is not None,fixed_reused_matches=self.fixed_reused,fixed_fresh_matches=self.fixed_fresh),
            seed_override=self.config["seed"],round_limit=self.settings["rounds"],large_maps=self.config["large_maps"])
        report["human_learning"]=self.human_learning
        report["search_learning"]=dict(self.search_learning,selected_for_evaluation=bool(self.search_learning.get("accepted") and self.digest(selected)==self.search_learning.get("result_sha256")))
        report["human_replay_schedule"]=self.human_schedule
        report["inference"]=self.inference.stats() if self.inference else {"mode":"local"}
        report.update(resource_control=self.resource_status(),worker_restarts=self.retired_restarts+sum(w.restarts for w in self.workers),training_scenarios=dict(self.training_scenarios),training_opponents=dict(self.training_opponents),training_curriculum=dict(self.training_curriculum),training_matchups=self.training_matchups.snapshot(),ppo_metrics=self.learning_metrics,prefetch_used=self.prefetch_used,prefetch_replayed=self.prefetch_replayed,rollout_packets=self.rollout_packets,optimized_samples=self.optimized_samples,resource_mode=self.args.resource_mode,tf32=self.args.tf32 and self.device=="cuda",performance=self.metrics.snapshot(),minibatch=self.args.minibatch,epochs=self.args.epochs,rollout_games=self.args.rollout_games)
        if self.league:report.update(league_shortlist=shortlist,league_matches=league_matches,league_rollout_opponents=dict(self.opponent_rollouts),league_war_opponent=self.league.get("war_opponent"))
        if self.autonomous:report["evolution"]=dict(mode="autonomous",branch=self.league["branch"],entropy=self.league["entropy"],archive_size=len(self.league["archive"]))
        save(self.run/"neural-training-report.json",report)
        self.set_phase("complete");self.telemetry(True)
        print("PARALLEL TRAIN PASS",json.dumps({k:report[k] for k in ("backend","parallel_workers","peak_parallel_workers","ppo_games","ppo_samples","optimizer_restored")}),flush=True)

    def close(self):
        for w in self.workers:
            w.resume()
        # Stop together; then reap. No JVM remains writing into the next cycle.
        for w in self.workers:
            (w.path/"stop").touch()
        for w in self.workers:
            w.close()
        for directory in (self.run/"workers").glob("[0-9]*"):
            if not directory.is_dir() or not directory.name.isdigit():continue
            for path in directory.glob("*-family.bin"):path.unlink(missing_ok=True)
            for path in directory.glob("*-spatial.bin"):path.unlink(missing_ok=True)
            shutil.rmtree(directory/"tmp",ignore_errors=True)
        if self.inference:self.inference.close()
        if self.gpu_probe:
            p,_=self.gpu_probe
            if p.poll() is None:p.kill()
            p.communicate()
        for path in self.run.glob("pipeline-*.bin"):path.unlink(missing_ok=True)
        shutil.rmtree(self.run/"native-lwjgl",ignore_errors=True)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run",type=Path,required=True)
    parser.add_argument("--backend",choices=("cpu","cuda","auto"),required=True)
    parser.add_argument("--workers",type=int,default=0)
    parser.add_argument("--worker-heap",default="768m")
    parser.add_argument("--worker-stall-seconds",type=int,default=300,help="retry a match after this many seconds without engine progress; 0 disables the timeout")
    parser.add_argument("--async-rollout",action=argparse.BooleanOptionalAction,default=True)
    parser.add_argument("--rollout-games",type=int,choices=resources.ROLLOUT_CHOICES,default=8)
    parser.add_argument("--rollout-max-mib",type=int,default=4096)
    parser.add_argument("--resource-mode",choices=("balanced","intensive"),default="balanced")
    parser.add_argument("--auto-worker-cap",type=int,default=0)
    parser.add_argument("--ram-reserve-mib",type=int,default=1536)
    parser.add_argument("--minibatch",type=int,default=512)
    parser.add_argument("--epochs",type=int,default=2)
    parser.add_argument("--inference",choices=("local","batched"),default="local")
    parser.add_argument("--fixed-cache",action=argparse.BooleanOptionalAction,default=True,help="reuse verified fixed-suite matches; fresh held-out and duels are unchanged")
    parser.add_argument("--inference-batch",type=int,default=0)
    parser.add_argument("--inference-wait-ms",type=float,default=.35)
    parser.add_argument("--tf32",action="store_true")
    parser.add_argument("--amp",action="store_true")
    parser.add_argument("--gradle",default="gradle")
    parser.add_argument("--max-minutes",type=int,default=0)
    args=parser.parse_args()
    args.run=args.run.resolve()
    if args.worker_stall_seconds!=0 and not 30<=args.worker_stall_seconds<=3600:parser.error("worker stall timeout must be 0 or 30–3600 seconds")
    try:
        c=Coordinator(args)
        try:c.run_cycle()
        finally:c.close()
    except KeyboardInterrupt:return 130
    except Exception as exc:
        print("Parallel trainer failed:",exc,file=sys.stderr,flush=True)
        raise
    return 0

if __name__=="__main__":
    signal.signal(signal.SIGTERM,lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    sys.exit(main())
