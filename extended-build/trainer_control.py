"""Start/resume the real trainer, using only structured, allowlisted arguments.

Never evaluates a shell command or initializes/overwrites a model on remote start.
The trainer's own exclusive data-directory lock remains the authority.
"""
import argparse
import fcntl
import json
import os
from pathlib import Path
import re
import shlex
import subprocess
import sys
import threading
import time
from monitor_settings import private_json
import resource_plan as resources

HERE=Path(__file__).resolve().parent
RECIPE=".trainer-launch.json"
# Match the trainer's validated runtime options; rules/rewards/matches come
# from the existing training profile, not a stale launch command.
CHOICES={"backend":("java","auto","cuda","cpu"),"resource_mode":("balanced","intensive"),"inference":("local","batched")}
INTS={"workers":(0,16),"auto_worker_cap":(0,16),"ram_reserve_mib":(512,16384),"minibatch":(32,16384),"epochs":(1,10),
      "rollout_games":(4,64),"rollout_max_mib":(128,32768),"inference_batch":(0,64),"worker_stall_seconds":(0,3600),
      "shortlist":(1,4),"league_games":(4,48),"nice":(0,19),"benchmark_games":(8,256),"benchmark_rounds":(1,600)}
BOOLS=("league","tf32","amp","display","async_rollout","fixed_cache")
DEFAULTS=dict(backend="auto",workers=0,worker_heap="768m",worker_stall_seconds=300,async_rollout=True,rollout_games=8,
              rollout_max_mib=4096,resource_mode="balanced",auto_worker_cap=0,ram_reserve_mib=1536,minibatch=512,epochs=2,
              league=False,shortlist=3,league_games=8,inference="batched",fixed_cache=True,inference_batch=0,inference_wait_ms=.35,
              tf32=False,amp=False,nice=10,display=False,benchmark_games=48,benchmark_rounds=120)
def read_json(path,default=None):
    try:
        if path.is_symlink() or path.stat().st_size>4*1024*1024:return default
        return json.loads(path.read_text())
    except (OSError,ValueError):return default

def active(root):
    try:
        with (root/".lock").open("rb") as f:
            try:fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB);return False
            except BlockingIOError:return True
    except FileNotFoundError:return False

def validate(d):
    if not isinstance(d,dict) or set(d)!=set(DEFAULTS):raise ValueError("Некорректный набор параметров запуска.")
    for k,options in CHOICES.items():
        if d[k] not in options:raise ValueError("Недопустимый параметр: "+k)
    for k,(lo,hi) in INTS.items():
        if type(d[k]) is not int or not lo<=d[k]<=hi:raise ValueError(f"{k}: допустимо {lo}–{hi}")
    for k in BOOLS:
        if type(d[k]) is not bool:raise ValueError("Некорректный флаг: "+k)
    m=re.fullmatch(r"(\d+)([mMgG])",d["worker_heap"]) if isinstance(d["worker_heap"],str) else None
    if not m or not 256<=int(m[1])*(1024 if m[2].lower()=="g" else 1)<=4096:raise ValueError("worker-heap: 256m–4g")
    if type(d["inference_wait_ms"]) not in (int,float) or not 0<=d["inference_wait_ms"]<=10:raise ValueError("inference-wait-ms: 0–10")
    if d["worker_stall_seconds"] and d["worker_stall_seconds"]<30:raise ValueError("worker-stall-seconds: 0 или 30–3600")
    if d["rollout_games"] not in resources.ROLLOUT_CHOICES:raise ValueError("Недопустимый rollout-games")
    if d["league_games"]%2:raise ValueError("league-games должно быть чётным")
    import benchmark
    benchmark.suite_id(d["benchmark_games"],d["benchmark_rounds"])
    if d["backend"]=="java" and (d["league"] or d["inference"]=="batched"):raise ValueError("Лига и batched inference требуют PyTorch.")
    return d

def argv(d):
    d=validate(d);out=[]
    for k,v in d.items():
        name="--"+k.replace("_","-")
        if k in BOOLS:
            if k in ("async_rollout","fixed_cache"):out.append(name if v else "--no-"+k.replace("_","-"))
            elif v:out.append(name)
        else:out.extend((name,str(v)))
    return out

class Parser(argparse.ArgumentParser):
    def error(self,message):raise ValueError(message)

def parse_options(s):
    if not isinstance(s,str):raise ValueError("Введи параметры запуска.")
    p=Parser(add_help=False,allow_abbrev=False,exit_on_error=False)
    for k,default in DEFAULTS.items():
        name="--"+k.replace("_","-")
        if k in BOOLS:
            p.add_argument(name,dest=k,action=argparse.BooleanOptionalAction,default=default)
        else:p.add_argument(name,dest=k,type=type(default),default=default,choices=CHOICES.get(k))
    try:return validate(vars(p.parse_args(shlex.split(s))))
    except argparse.ArgumentError as exc:raise ValueError(str(exc)) from None

def record_launch(root,args):
    # Called by the trainer after validation, not a copy of arbitrary sys.argv.
    d={k:getattr(args,k) for k in DEFAULTS}
    private_json(root/RECIPE,validate(d))

def previous_options(root):
    saved=read_json(root/RECIPE)
    if saved is not None:
        # Only migrate the known previous recipe schema; retain the user's
        # exact validated launch flags instead of discarding them.
        if isinstance(saved,dict) and set(saved)==set(DEFAULTS)-{"fixed_cache"}:
            saved=dict(saved,fixed_cache=DEFAULTS["fixed_cache"])
        try:return validate(saved),"saved"
        except (ValueError,TypeError):pass
    d=dict(DEFAULTS);state=read_json(root/"state.json",{}) or {}
    name=state.get("active") if isinstance(state,dict) else None
    runs=root/"runs"
    try:
        names=sorted((x.name for x in runs.iterdir() if x.is_dir() and not x.is_symlink()),reverse=True)
    except OSError:names=[]
    if isinstance(name,str) and Path(name).name==name and name in names:names.remove(name);names.insert(0,name)
    for name in names:
        cfg=read_json(runs/name/"config.json")
        if not isinstance(cfg,dict):continue
        for k in DEFAULTS:
            if k in cfg and type(cfg[k]) is type(DEFAULTS[k]):d[k]=cfg[k]
        d["league"]=bool(cfg.get("league"))
        telemetry=read_json(runs/name/"parallel.json",{}) or {}
        d["amp"]=bool(telemetry.get("amp",False))
        if "inference" not in cfg:d["inference"]="batched" if telemetry.get("inference") else ("local" if d["backend"]=="java" else "batched")
        suite=cfg.get("benchmark_id")
        if isinstance(suite,str):
            m=re.fullmatch(r"classic-v1-p(\d+)-r(\d+)",suite)
            if m:d["benchmark_games"],d["benchmark_rounds"]=map(int,m.groups())
        try:return validate(d),"inferred"
        except ValueError:break
    return dict(DEFAULTS),"default"

class Trainer:
    def __init__(self,root,controller):
        self.root=root;self.ctl=controller;self.lock=threading.RLock()
        self.process=None;self.started=0;self.exit_code=None;self.error=None
        self.options,self.source=previous_options(root);self.recipe_stamp=self.stamp()
    def stamp(self):
        try:return (self.root/RECIPE).stat().st_mtime_ns
        except OSError:return None
    def reload(self):
        stamp=self.stamp()
        if stamp!=self.recipe_stamp:
            self.options,self.source=previous_options(self.root);self.recipe_stamp=stamp
    def save(self,s):
        d=parse_options(s)
        with self.lock:
            private_json(self.root/RECIPE,d);self.options=d;self.source="saved";self.recipe_stamp=self.stamp()
    def _runtime_locked(self):
        if self.process is not None:
            code=self.process.poll()
            if code is not None:self.exit_code=code;self.process=None
        running=active(self.root)
        starting=bool(self.process and not running)
        return dict(running=running,starting=starting,exit_code=None if running or starting else self.exit_code,
                    error=None if running or starting else self.error,
                    can_start=all((self.root/n).is_file() for n in ("state.json","champion.bin","working-policy.bin")))
    def runtime_state(self):
        with self.lock:return self._runtime_locked()
    def state(self):
        with self.lock:
            self.reload()
            return dict(self._runtime_locked(),source=self.source,options=shlex.join(argv(self.options)))
    def start(self,*,finish_play=False):
        # Coordinate all launch sources and browser-game transitions. Only the
        # explicit finish-and-resume action is allowed to close a running game.
        with self.lock,self.ctl.lock:
            self.reload()
            p=self.ctl.state()
            if not finish_play and (p.get("playing") or p.get("launching")):
                raise ValueError("Сначала заверши браузерную партию.")
            released=bool(p.get("requested"))
            if finish_play or released:
                # The engine is allowed to flush the result before we release
                # the pause lease. A stopped trainer must be checked AFTER this.
                self.ctl.resume()
            if active(self.root):
                self.error=None
                return "Пауза снята. Ожидаем продолжения игровых задач." if released else "Обучение уже запущено."
            if self.process is not None and self.process.poll() is None:
                return "Тренер уже запускается."
            if not all((self.root/n).is_file() for n in ("state.json","champion.bin","working-policy.bin")):
                self.error="Не найдены сохранённые веса и state.json. Сначала создай обучение на ПК."
                raise ValueError(self.error)
            flags=argv(self.options)
            # Do not let a monitor launch into another data directory, recreate
            # weights or run arbitrary executables. No shell is ever involved.
            cmd=[sys.executable,str(HERE/"train-forever.py"),"--data-dir",str(self.root),*flags]
            self.error=None;self.exit_code=None
            env=os.environ.copy()
            for k in ("ANTIYOY_TELEGRAM_TOKEN","ANTIYOY_LAN_PASSWORD"):env.pop(k,None)
            log=self.root/"monitor-trainer.log"
            try:
                fd=os.open(log,os.O_WRONLY|os.O_CREAT|os.O_TRUNC|os.O_NOFOLLOW,0o600)
                with os.fdopen(fd,"wb") as file:
                    self.process=subprocess.Popen(cmd,cwd=HERE.parent,stdout=file,stderr=subprocess.STDOUT,stdin=subprocess.DEVNULL,start_new_session=True,env=env)
            except OSError:
                self.error="Не удалось запустить Python-тренер. Проверь журнал запуска."
                raise
            self.started=time.monotonic()
            return "Запуск тренера запрошен. Статус покажет фактический запуск; при ошибке см. журнал в настройках."
    def log_tail(self):
        try:
            p=self.root/"monitor-trainer.log"
            if p.is_symlink():return ""
            with p.open("rb") as f:
                end=f.seek(0,2);f.seek(max(0,end-12288));return f.read(12288).decode("utf-8","replace")
        except OSError:return ""
