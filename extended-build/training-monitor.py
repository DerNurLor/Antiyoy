#!/usr/bin/env python3
"""Local Antiyoy self-play dashboard and interactive browser match controller."""
import argparse
import fcntl
from functools import lru_cache
import importlib.util
import json
import training_profile as profiles
import benchmark
import training_storage
import monitor_export
import resource_plan as resources
import human_replay
import match_review
import mobile_link
import zipfile
import monitor_access
import gzip
import os
from monitor_settings import Settings
from trainer_control import Trainer
from telegram_bot import Bot, TOKEN_RE
import ssl
import threading
import shutil
import tempfile
from datetime import datetime, timezone
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs

HERE = Path(__file__).resolve().parent
LIMIT = 2 * 1024 * 1024
spec = importlib.util.spec_from_file_location("browser_control", HERE/"browser-control.py")
browser_control = importlib.util.module_from_spec(spec)
spec.loader.exec_module(browser_control)


def read_json(path, default=None, limit=LIMIT):
    try:
        with path.open("rb") as f:
            data = f.read(limit + 1)
        if len(data) <= limit:
            value = json.loads(data,parse_constant=reject_constant)
            if isinstance(value, dict):
                return value
    except (OSError, ValueError):
        pass
    return default


def reject_constant(value):
    raise ValueError('Non-finite JSON value: '+value)


def revision(path):
    try:
        st=path.stat();return f'{st.st_ino}:{st.st_size}:{st.st_mtime_ns}'
    except OSError:return 'missing'


@lru_cache(maxsize=8)
def _history(path,rev,count):
    """Scan backwards up to 8 MiB, rather than truncating to 512 KiB on large profiles."""
    result=[]
    try:
        with path.open('rb') as f:
            end=f.seek(0,2);start=max(0,end-8*1024*1024)
            pos=end;carry=b''
            while pos>start and len(result)<count:
                left=max(start,pos-65536);f.seek(left);chunk=f.read(pos-left)+carry
                lines=chunk.split(b'\n');carry=lines.pop(0);pos=left
                if pos==0:lines.insert(0,carry);carry=b''
                for line in reversed(lines):
                    try:entry=json.loads(line,parse_constant=reject_constant)
                    except ValueError:continue
                    if isinstance(entry,dict) and entry.get('event')=='completed':
                        result.append(entry)
                        if len(result)>=count:break
    except OSError:pass
    return list(reversed(result))


def latest_history(root,count=120):
    path=root/'history.jsonl'
    return _history(path,revision(path),count)

def lock_active(root):
    try:
        with (root / ".lock").open("rb") as f:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return True
            return False
    except OSError:
        return False


def safe_run(root, name):
    if not isinstance(name, str) or not name or Path(name).name != name or name in (".", ".."):
        return None
    runs = (root / "runs").resolve()
    child = (runs / name).resolve()
    return child if child.parent == runs and child.is_dir() else None


@lru_cache(maxsize=8)
def storage_usage(root,bucket):
    # Counting directory entries and unique inodes can cost I/O on long runs.
    return training_storage.allocated(root)


def storage_status(root):
    try:
        usage=storage_usage(root,int(time.monotonic()//20))
        previous=read_json(root/'storage-status.json',{})
        config=training_storage.settings(root)
        limit=int(config['limit_gib']*training_storage.GIB)
        return dict(previous,**dict(usage,limit_bytes=limit,keep_recent=config['keep_recent'],over_limit=bool(limit and usage['allocated_bytes']>=limit)))
    except (OSError,ValueError,TypeError):return None


@lru_cache(maxsize=12)
def diagnostic_file(path, rev):
    return read_json(path,{},limit=16*1024*1024)


def training_diagnostics(root, active):
    """Bounded recent-run view. Full archives stay available in the JSON export."""
    try:
        names=sorted((p.name for p in (root/"runs").iterdir() if p.is_dir() and not p.is_symlink()),reverse=True)[:12]
    except OSError:names=[]
    if active and active not in names:names.insert(0,active)
    out=[]
    for name in names:
        run=safe_run(root,name)
        if not run:continue
        def read(name):
            path=run/name
            return diagnostic_file(path,revision(path))
        ppo=read("ppo-metrics.json").get("rows",[])
        validation=read("validation.json").get("rows",[])
        evaluations=read("evaluations.json").get("rows",[])
        partial=read("evaluation-current.json")
        matchups=read("progress.json").get("training_matchups")
        if not (ppo or validation or evaluations or partial or matchups):continue
        # Show latest validation/heldout candidate, never confuse a reference or
        # historical rival with the learner. Partial validation explicitly marked.
        candidate=next((x for x in reversed(evaluations) if x.get("stage")==3),None)
        if not candidate:candidate=next((x for x in reversed(evaluations) if x.get("stage")==2),None)
        if partial.get("stage")==2 and not partial.get("complete"):
            scenarios=partial.get("scenarios",[]);source=dict(stage=2,complete=False,ppo_games=partial.get("ppo_games"),collected=partial.get("collected"),target=partial.get("target"),sha256=partial.get("sha256"))
        elif candidate:
            scenarios=candidate.get("metrics",{}).get("scenarios",[])
            source=dict(stage=candidate.get("stage"),complete=True,ppo_games=candidate.get("ppo_games"),collected=candidate.get("metrics",{}).get("matches"),sha256=candidate.get("sha256"))
        else:scenarios=[];source={}
        compact=[]
        for x in scenarios:
            compact.append({k:x.get(k) for k in ("map_size","factions","matches","wins_by_territory","model_mean_territory","model_mean_quality","model_seats","model_survivors","model_mean_placement")})
        vrows=[]
        for x in validation[-128:]:
            m=x.get("metrics",{})
            vrows.append(dict(ppo_games=x.get("ppo_games"),sha256=x.get("sha256"),matches=m.get("matches"),wins=m.get("wins_by_territory"),quality=m.get("model_mean_quality"),survivors=m.get("model_survivors"),seats=m.get("model_seats")))
        out.append(dict(run=name,ppo=ppo[-600:],validation=vrows,scenario_source=source,scenarios=compact,training_matchups=matchups,search_learning=read("neural-training-report.json").get("search_learning") or read("progress.json").get("search_learning")))
    return out


@lru_cache(maxsize=4)
def human_summary(root,bucket):
    return human_replay.summary(root)

def status(root, worker=0, history_rev=None, observe=True, preferred=None, detailed=True, include_live=True):
    now = int(time.time() * 1000)
    state = read_json(root / "state.json", {})
    rev=revision(root/'history.jsonl');history=latest_history(root)
    running = lock_active(root)
    active = state.get("active")
    name = active or (history[-1].get("run") if history else None)
    run = safe_run(root, name)
    progress = read_json(run / "progress.json", {}) if run else {}
    config = read_json(run / "config.json", {}) if run else {}
    parallel=read_json(run/"parallel.json",{}) if run else {}
    parallel_age=None;parallel_fresh=False;selected_worker=None;job=None;live=None;worker_auto=worker=="auto"
    is_parallel=bool(parallel or config.get('backend') in ('cpu','cuda','auto'))
    if is_parallel and run:
        stamp=parallel.get('timestamp_ms')
        if type(stamp) is not int:
            try:stamp=int((run/'parallel.json').stat().st_mtime*1000)
            except OSError:stamp=None
        if stamp is not None:parallel_age=now-stamp
        parallel_fresh=bool(running and active and parallel_age is not None and -1000<=parallel_age<=5000 and parallel.get('phase')!='complete')
        n=parallel.get('workers',0)
        n=n if type(n) is int and 0<=n<=16 else 0
        if n:
            states={x.get("id"):x for x in parallel.get("worker_states",[]) if type(x.get("id")) is int and 0<=x["id"]<n}
            valid_preferred=type(preferred) is int and 0<=preferred<n
            if worker_auto:
                busy=[i for i,x in states.items() if x.get("job")]
                playing=[i for i in busy if states[i].get("status") not in ("retrying","starting","slow")]
                choices=playing or busy
                selected_worker=preferred if valid_preferred and preferred in choices else min(choices) if choices else preferred if valid_preferred else 0
            else:
                selected_worker=min(max(0,worker if type(worker) is int else 0),n-1)
            job=states.get(selected_worker,{}).get("job")
            path=run/'workers'/str(selected_worker)
            if observe and running and active and path.is_dir() and (job or not parallel.get("worker_states")):
                try:(path/'.monitor-heartbeat').touch()
                except OSError:pass
            live=read_json(path/'live.json',limit=16*1024*1024) if include_live else None
            if live and live.get('cells'):
                live=dict(live,worker=selected_worker,ppo_games=progress.get('ppo_games',0),ppo_samples=progress.get('ppo_samples',0),loss=parallel.get('loss'))
            else:live=None
        # Old trainers consume the global heartbeat, new workers only the selected one.
        if observe and not parallel.get('telemetry_version') and running and active:
            try:(root/'.monitor-heartbeat').touch()
            except OSError:pass
    elif run:
        live=read_json(run/'live.json',limit=16*1024*1024) if include_live else None
        if observe and running and active:
            try:(root/'.monitor-heartbeat').touch()
            except OSError:pass
    snapshot_age=max(0,now-live["timestamp_ms"]) if live and type(live.get("timestamp_ms")) is int else None
    job_matches=bool(live and (not is_parallel or job and live.get("stage")==job.get("stage")
                and live.get("match_index")==job.get("index",-1)+1
                and (not live.get("job_id") or str(live["job_id"])==str(job.get("id")))))
    actual_live=bool(running and active and snapshot_age is not None and -1000<=now-live["timestamp_ms"]<=5000 and job_matches)
    if is_parallel:
        actual_live=bool(actual_live and parallel_fresh and parallel.get("phase") in ("rollout","evaluation"))
    if not running or not active:snapshot_status="stopped"
    elif is_parallel and parallel.get("phase")=="paused":snapshot_status="paused"
    elif is_parallel and not parallel_fresh:snapshot_status="telemetry_stale"
    elif is_parallel and not job:snapshot_status="idle"
    elif not live:snapshot_status="waiting"
    elif not job_matches:snapshot_status="previous"
    elif actual_live:snapshot_status="live"
    elif is_parallel and parallel.get("phase")=="optimization":snapshot_status="background"
    else:snapshot_status="stale"
    try: profile=profiles.load(root);profile_error=None
    except (ValueError,OSError) as exc:profile=profiles.preset();profile_error=str(exc)
    suite=state.get("benchmark_id")
    bench=read_json(root/"benchmarks"/suite/"index.json",{}) if benchmark.valid_id(suite) else {}
    league_suite=config.get("benchmark_id") if config.get("league") else suite
    league_data=read_json(root/"leagues"/league_suite/"index.json",{},limit=16*1024*1024) if benchmark.valid_id(league_suite) else {}
    try:resource_control=resources.load_control(root);resource_error=None
    except (OSError,ValueError) as exc:resource_control=dict(resources.CONTROL_DEFAULT);resource_error=str(exc)
    d=dict(human_experience=human_replay.summary(root) if detailed else human_summary(root,int(time.monotonic()//2)),resource_control=resource_control,resource_error=resource_error,diagnostics_runs=training_diagnostics(root,name) if detailed else [],storage=storage_status(root),league=league_data,parallel=parallel,parallel_fresh=parallel_fresh,parallel_age_ms=parallel_age,selected_worker=selected_worker,worker_auto=worker_auto,selected_job=job,snapshot_status=snapshot_status,snapshot_age_ms=snapshot_age,snapshot_job_matches=job_matches,benchmark=bench,profile=profile,profile_error=profile_error,presets={name:profiles.preset(name) for name in profiles.WEIGHTS} if detailed else {},now_ms=now, running=running, live_fresh=actual_live, state=state,
                active_run=active, viewed_run=name, config=config, progress=progress,live=live,history_revision=rev)
    if history_rev!=rev:d['history']=history
    return d

def observer_query(query):
    q=parse_qs(query)
    value=q.get("worker",["auto"])[0]
    try:worker="auto" if value=="auto" else int(value)
    except ValueError:worker="auto"
    try:preferred=int(q.get("preferred",["-1"])[0])
    except ValueError:preferred=None
    return worker,preferred

def server(root, port, *, lan=False, password=None, tls=None, telegram_token=None, telegram_reset=False):
    root.mkdir(parents=True, exist_ok=True)
    html = (HERE / "training-monitor.html").read_bytes()
    login_html=(HERE/"monitor-login.html").read_bytes()
    prefs=Settings(root)
    if lan or password is not None or telegram_token is not None:
        d=dict(prefs.value)
        if lan:d["lan"]=True
        if password is not None:d["password"]=monitor_access.password_record(password) if password else None
        if telegram_token is not None:
            if not TOKEN_RE.fullmatch(telegram_token):raise ValueError("Invalid Telegram token")
            d.update(telegram_enabled=True,telegram_token=telegram_token)
        prefs.save(d)
    access=monitor_access.Access(prefs.value["lan"],secure=tls is not None,record=prefs.value["password"])
    ssl_context=None
    if tls:
        ssl_context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ssl_context.minimum_version=ssl.TLSVersion.TLSv1_2
        ssl_context.load_cert_chain(*tls)
    mobile=mobile_link.MobileLink(root)
    mobile_slots=threading.BoundedSemaphore(2)
    review_slots=threading.BoundedSemaphore(2)
    ctl=browser_control.Controller(root)
    trainer=Trainer(root,ctl)
    resource_lock=threading.RLock()
    config_lock=threading.RLock()
    status_lock=threading.Lock()
    bot=None;previous_bot=None
    closing=threading.Event()
    def bot_snapshot(observe=False,include_live=False,detailed=False):
        if not status_lock.acquire(timeout=3):raise ValueError("Монитор занят сбором статистики. Попробуй позже.")
        try:
            result=status(root,"auto",observe=observe,detailed=detailed,include_live=include_live)
            result["play"]=ctl.state()
            result["trainer"]=trainer.runtime_state()
            return result
        finally:status_lock.release()
    def configure_bot(reset=False):
        nonlocal bot,previous_bot
        with config_lock:
            if bot:
                bot.done.set()
                previous_bot=bot.thread
                bot=None
            if prefs.value["telegram_enabled"]:
                bot=Bot(root,prefs.value["telegram_token"],ctl,bot_snapshot,resource_lock,reset=reset,trainer=trainer)
                bot.start(after=previous_bot)
    def refresh_network():
        while not closing.wait(30):access.refresh_interfaces()
    def panel_settings(admin):
        t=trainer.state()
        if not admin:
            return dict(admin=False,control_token=ctl.control_token,trainer={k:t[k] for k in ("running","starting","can_start","exit_code","error")})
        with config_lock:
            d=dict(admin=True,control_token=ctl.control_token,trainer=t,mobile=mobile.public(),
                   lan=dict(enabled=access.lan,password_enabled=access.record is not None,secure=access.secure,
                            addresses=[str(i.ip) for i in access.interfaces]),
                   telegram=dict(enabled=prefs.value["telegram_enabled"],has_token=bool(prefs.value["telegram_token"]),
                                 **(bot.public_state() if bot else dict(connection="disabled"))),error=prefs.error)
        return d
    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(15)
        def admin(self):
            return access.local_admin(self.headers.get("Host",""),self.client_address[0],self.server.server_port)
        def admitted(self):
            if not access.allowed(self.headers.get("Host",""),self.headers.get("Origin"),self.client_address[0],self.server.server_port):
                self.send_error(403);return False
            return True
        def authenticated(self):
            return access.authenticate(self.headers.get("Cookie"),self.headers.get("Host",""),self.client_address[0],self.server.server_port)
        def authorize(self):
            if not self.admitted():return False
            if self.authenticated():return True
            self.json_reply({"error":"Требуется вход в монитор."},401);return False
        def reply_headers(self,size,content_type,code=200,filename=None,cookie=None):
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(size))
            if filename:self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
            if cookie:self.send_header("Set-Cookie",cookie)
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy","no-referrer")
            self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'unsafe-inline'; img-src 'self' blob:; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'")
            self.end_headers()
        def reply(self,payload,content_type,code=200,cookie=None):
            self.reply_headers(len(payload),content_type,code,cookie=cookie)
            try:self.wfile.write(payload)
            except (BrokenPipeError,ConnectionResetError,TimeoutError):pass
        def json_reply(self,data,code=200,cookie=None):
            self.reply(json.dumps(data,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode(),"application/json; charset=utf-8",code,cookie)
        def do_GET(self):
            url=urlsplit(self.path);path=url.path
            if path=="/":
                if self.admitted():self.reply(html if self.authenticated() else login_html,"text/html; charset=utf-8")
                return
            if path=="/api/mobile/model":
                if not self.admitted():return
                if not mobile.authorize(self.headers.get("Authorization")):self.send_error(401);return
                if not mobile_slots.acquire(blocking=False):self.send_error(503);return
                try:
                    sha,model=mobile.model()
                    if self.headers.get("If-None-Match")=='"'+sha+'"':
                        self.send_response(304);self.send_header("Content-Length","0");self.end_headers();return
                    self.send_response(200);self.send_header("Content-Type","application/octet-stream");self.send_header("Content-Length",str(model.stat().st_size));self.send_header("ETag",'"'+sha+'"');self.send_header("Cache-Control","no-store");self.end_headers()
                    with model.open("rb") as f:shutil.copyfileobj(f,self.wfile,65536)
                except (ValueError,OSError) as exc:
                    try:self.send_error(503,"Model unavailable")
                    except OSError:pass
                finally:mobile_slots.release()
                return
            if not self.authorize():return
            if path=="/review-ui.js":
                self.reply((HERE/"review-ui.js").read_bytes(),"application/javascript; charset=utf-8")
            elif path=="/api/settings":
                self.json_reply(panel_settings(self.admin()))
            elif path=="/api/trainer/log":
                if not self.admin():self.send_error(403);return
                self.json_reply({"log":trainer.log_tail()})
            elif path=="/api/status":
                if not status_lock.acquire(blocking=False):
                    self.json_reply({"error":"Сбор статистики ещё выполняется. Повторяем запрос."},503);return
                try:
                    worker,preferred=observer_query(url.query)
                    d=status(root,worker,parse_qs(url.query).get("history_rev",[None])[0],observe=parse_qs(url.query).get("observe",["1"])[0]!="0",preferred=preferred,detailed=parse_qs(url.query).get("detail",["1"])[0]!="0")
                    d["play"]=ctl.state()
                    d["trainer"]=trainer.runtime_state()
                    self.json_reply(d)
                except (OSError,ValueError,TypeError,KeyError,AttributeError,RecursionError) as exc:
                    print("Monitor status error:",type(exc).__name__,flush=True)
                    self.json_reply({"error":"Ошибка чтения статистики. Настройки доступны; проверь журнал монитора."},500)
                finally:status_lock.release()
            elif path=="/api/export":
                worker,preferred=observer_query(url.query)
                mode=parse_qs(url.query).get("mode",["compact"])[0]
                if mode not in ("compact","full","full-json"):self.send_error(400);return
                with tempfile.SpooledTemporaryFile(max_size=512*1024,mode="w+b") as output:
                    try:
                        snapshot=status(root,worker,observe=False,preferred=preferred,detailed=mode!="compact",include_live=mode!="compact")
                        play=ctl.state()
                        snapshot["trainer"]=trainer.runtime_state()
                        if mode=="full":
                            with gzip.GzipFile(fileobj=output,mode="wb",mtime=0) as compressed:
                                monitor_export.write_report(compressed,root,snapshot,play,mode="full")
                        else:monitor_export.write_report(output,root,snapshot,play,mode="compact" if mode=="compact" else "full")
                        size=output.tell();output.seek(0)
                    except (OSError,ValueError,RecursionError):
                        self.json_reply({"error":"Не удалось сформировать диагностический отчёт"},500);return
                    filename="antiyoy-report-"+datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")+(".json.gz" if mode=="full" else ".json")
                    self.reply_headers(size,"application/gzip" if mode=="full" else "application/json; charset=utf-8",filename=filename)
                    try:shutil.copyfileobj(output,self.wfile,length=65536)
                    except (OSError,ConnectionResetError):pass
            elif path=="/api/reviews":
                try:
                    offset=int(parse_qs(url.query).get("offset",["0"])[0])
                    self.json_reply(match_review.listing(root,offset))
                except (ValueError,OSError):self.send_error(400)
            elif path.startswith("/api/reviews/"):
                if not review_slots.acquire(blocking=False):self.send_error(503);return
                try:
                    with match_review.open_review(root,path.rsplit("/",1)[-1]) as f:
                        self.reply_headers(os.fstat(f.fileno()).st_size,"application/octet-stream")
                        shutil.copyfileobj(f,self.wfile,65536)
                except FileNotFoundError:self.send_error(404)
                except ValueError:self.send_error(422,"Invalid visual replay")
                except (BrokenPipeError,ConnectionResetError,TimeoutError):pass
                except OSError:self.send_error(503)
                finally:review_slots.release()
            elif path=="/api/play/frame":
                frame=ctl.frame(parse_qs(url.query).get("session",[None])[0])
                if frame:self.reply(frame,"image/jpeg")
                else:self.send_error(404)
            else:self.send_error(404)
        def do_POST(self):
            if not self.admitted():return
            path=urlsplit(self.path).path
            if path.startswith("/api/mobile/replay/"):
                if not mobile.authorize(self.headers.get("Authorization")):self.send_error(401);return
                if not mobile_slots.acquire(blocking=False):self.send_error(503);return
                try:
                    if self.headers.get("Content-Type")!="application/zip":raise ValueError("Expected ZIP")
                    result=mobile.accept(path.rsplit("/",1)[-1],self.rfile,int(self.headers.get("Content-Length","0")))
                    self.json_reply(result)
                except (ValueError,OSError,zipfile.BadZipFile,RuntimeError,TypeError,KeyError) as exc:self.json_reply({"error":"Replay not accepted: "+str(exc)[:180]},400)
                finally:mobile_slots.release()
                return
            if path!="/api/login":
                if not self.authenticated():self.json_reply({"error":"Требуется вход."},401);return
                if self.headers.get("X-Antiyoy-Token")!=ctl.control_token:self.send_error(403);return
                if path.startswith("/api/settings/") and not self.admin():self.send_error(403);return
            try:
                length=int(self.headers.get("Content-Length","0"))
                limit=1024*1024 if path=="/api/login" or path.startswith("/api/settings/") else 16384
                if not 0<=length<=limit or self.headers.get("Content-Type","").split(";")[0]!="application/json":
                    self.send_error(400);return
                body=self.rfile.read(length)
                if len(body)!=length:raise ValueError("Неполный запрос")
                data=json.loads(body or b"{}")
                if not isinstance(data,dict):raise ValueError("Invalid request")
                if path=="/api/login":
                    if self.admin():self.json_reply({"ok":True});return
                    result,key=access.login(data.get("password"),self.client_address[0])
                    if result=="ok":self.json_reply({"ok":True},cookie=access.cookie(key))
                    elif result=="limited":self.json_reply({"error":"Слишком много попыток. Подожди минуту."},429)
                    elif result=="disabled":self.json_reply({"ok":True} if self.authenticated() else {"error":"LAN отключена."},200 if self.authenticated() else 403)
                    else:self.json_reply({"error":"Неверный пароль."},401)
                    return
                if path=="/api/settings/mobile":
                    self.json_reply(mobile.configure(data));return
                if path=="/api/settings/lan":
                    with config_lock:
                        value=prefs.update_lan(data);access.update(value["lan"],value["password"])
                    self.json_reply(panel_settings(True));return
                if path=="/api/settings/telegram":
                    with config_lock:
                        old=(prefs.value["telegram_enabled"],prefs.value["telegram_token"])
                        value=prefs.update_telegram(data)
                        # Retry even if settings are unchanged and previous attempt failed.
                        if old!=(value["telegram_enabled"],value["telegram_token"]) or not bot or bot.connection=="error":
                            configure_bot()
                    self.json_reply(panel_settings(True));return
                if path=="/api/settings/telegram-pair":
                    with config_lock:
                        if not prefs.value["telegram_enabled"]:raise ValueError("Сначала включи Telegram.")
                        configure_bot(reset=True)
                    self.json_reply(panel_settings(True));return
                if path=="/api/settings/trainer":
                    trainer.save(data.get("options"))
                    self.json_reply(panel_settings(True));return
                if path=="/api/trainer/start":
                    message=trainer.start()
                    self.json_reply({"ok":True,"message":message,"trainer":trainer.runtime_state()});return
                if path=="/api/profile":profiles.save(root,data.get("profile"))
                elif path=="/api/resources":
                    with resource_lock:result=resources.save_control(root,data.get("resources"))
                    self.json_reply({"ok":True,"resources":result});return
                elif path=="/api/play/pause":ctl.pause()
                elif path=="/api/play/start":ctl.start(data)
                elif path=="/api/play/resume":
                    message=trainer.start(finish_play=True)
                    self.json_reply({"ok":True,"message":message,"trainer":trainer.runtime_state(),"play":ctl.state()});return
                elif path=="/api/play/close":
                    # Close a match and release its lease, but do not launch a
                    # trainer that was intentionally stopped (e.g. inspection).
                    ctl.resume()
                elif path=="/api/play/input":ctl.input(data.get("events"),data.get("session"))
                else:self.send_error(404);return
                self.json_reply({"ok":True})
            except (ValueError,OSError) as exc:self.json_reply({"error":str(exc)[:500]},400)
        def log_message(self, fmt, *args):pass
    class Server(ThreadingHTTPServer):
        daemon_threads=True
        slots=threading.BoundedSemaphore(24)
        def process_request(self,request,address):
            if not self.slots.acquire(blocking=False):
                self.shutdown_request(request);return
            try:super().process_request(request,address)
            except BaseException:self.slots.release();raise
        def process_request_thread(self,request,address):
            try:super().process_request_thread(request,address)
            finally:self.slots.release()
        def server_close(self):
            closing.set()
            with config_lock:
                if bot:bot.done.set()
            ctl.close()
            super().server_close()
    httpd=None
    try:
        # Live LAN toggling needs the same listener. Admission is always checked
        # first; disabled LAN rejects all non-loopback requests.
        httpd=Server(("0.0.0.0",port),Handler)
        httpd.lan_interfaces=access.interfaces
        if ssl_context:httpd.socket=ssl_context.wrap_socket(httpd.socket,server_side=True)
        configure_bot(reset=telegram_reset)
        threading.Thread(target=refresh_network,name="antiyoy-network-refresh",daemon=True).start()
        return httpd
    except Exception:
        if httpd is not None:httpd.server_close()
        else:ctl.close()
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=Path.home()/".local/share/antiyoy-training")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--open", action="store_true", help="open default browser")
    parser.add_argument("--lan",action="store_true",help="enable LAN access (settings can also be changed live in the panel)")
    parser.add_argument("--tls-cert",type=Path,help="PEM certificate for HTTPS (optional)")
    parser.add_argument("--tls-key",type=Path,help="PEM private key for HTTPS")
    parser.add_argument("--telegram",action="store_true",help="use ANTIYOY_TELEGRAM_TOKEN if set; otherwise configure Telegram in the panel")
    parser.add_argument("--telegram-reset-owner",action="store_true",help="reset owner pairing when the saved bot is enabled")
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error("port must be 1024..65535")
    if bool(args.tls_cert)!=bool(args.tls_key):parser.error("Use --tls-cert and --tls-key together")
    # Legacy flags are optional conveniences; the normal startup never waits
    # for hidden terminal input. Saved preferences are applied automatically.
    password=os.environ.get("ANTIYOY_LAN_PASSWORD") if args.lan else None
    token=os.environ.get("ANTIYOY_TELEGRAM_TOKEN") if args.telegram else None
    if token and not TOKEN_RE.fullmatch(token):
        print("Invalid Telegram token in environment; configure a valid token in the panel.",flush=True);token=None
    tls=(args.tls_cert,args.tls_key) if args.tls_cert else None
    with server(args.data_dir.expanduser().resolve(),args.port,lan=args.lan,password=password,tls=tls,telegram_token=token,telegram_reset=args.telegram_reset_owner) as httpd:
        scheme="https" if tls else "http"
        url = f"{scheme}://127.0.0.1:{httpd.server_port}"
        print(f"Antiyoy self-play monitor: {url}\nCtrl+C closes any browser match and resumes training.", flush=True)
        if args.lan:
            print("LAN: адреса для телефона и других устройств:",flush=True)
            for iface in httpd.lan_interfaces:print(f"  {scheme}://{iface.ip}:{httpd.server_port}",flush=True)
            if not tls:print("Внимание: HTTP без шифрования, используй только доверенную локальную сеть. Для HTTPS: --tls-cert и --tls-key.",flush=True)
        if args.open:
            import webbrowser
            webbrowser.open(url)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
