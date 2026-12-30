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
import monitor_access
import gzip
import os
import getpass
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


@lru_cache(maxsize=96)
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
        if not (ppo or validation or evaluations or partial):continue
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
        out.append(dict(run=name,ppo=ppo[-600:],validation=vrows,scenario_source=source,scenarios=compact))
    return out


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
    d=dict(human_experience=human_replay.summary(root),resource_control=resource_control,resource_error=resource_error,diagnostics_runs=training_diagnostics(root,name) if detailed else [],storage=storage_status(root),league=league_data,parallel=parallel,parallel_fresh=parallel_fresh,parallel_age_ms=parallel_age,selected_worker=selected_worker,worker_auto=worker_auto,selected_job=job,snapshot_status=snapshot_status,snapshot_age_ms=snapshot_age,snapshot_job_matches=job_matches,benchmark=bench,profile=profile,profile_error=profile_error,presets={name:profiles.preset(name) for name in profiles.WEIGHTS} if detailed else {},now_ms=now, running=running, live_fresh=actual_live, state=state,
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
    access=monitor_access.Access(lan,password,secure=tls is not None)
    if lan and not access.interfaces:
        raise ValueError("Не найден локальный IPv4-интерфейс. Подключись к LAN/Wi-Fi и проверь команду ip -4 addr.")
    ssl_context=None
    if tls:
        ssl_context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ssl_context.minimum_version=ssl.TLSVersion.TLSv1_2
        ssl_context.load_cert_chain(*tls)
    ctl = browser_control.Controller(root)
    resource_lock=threading.RLock()
    bot=None
    def bot_snapshot(observe=False,include_live=False,detailed=False):
        result=status(root,"auto",observe=observe,detailed=detailed,include_live=include_live)
        result["play"]=ctl.state()
        return result
    class Handler(BaseHTTPRequestHandler):
        def authorize(self):
            peer=self.client_address[0]
            if not access.allowed(self.headers.get("Host",""),self.headers.get("Origin"),peer,self.server.server_port):
                self.send_error(403);return False
            result=access.authenticate(self.headers.get("Authorization"),peer)
            if result=="ok":return True
            if result=="limited":
                self.send_response(429);self.send_header("Retry-After","60")
            else:
                self.send_response(401);self.send_header("WWW-Authenticate",'Basic realm="Antiyoy LAN", charset="UTF-8"')
            self.send_header("Cache-Control","no-store");self.send_header("Content-Length","0");self.end_headers()
            return False

        def reply_headers(self,size,content_type,code=200,filename=None):
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(size))
            if filename:self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy","no-referrer")
            self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src 'self' blob:; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'")
            self.end_headers()

        def reply(self,payload,content_type,code=200):
            self.reply_headers(len(payload),content_type,code)
            try:self.wfile.write(payload)
            except (BrokenPipeError,ConnectionResetError):pass

        def json_reply(self,data,code=200):
            self.reply(json.dumps(data,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode(),"application/json; charset=utf-8",code)

        def do_GET(self):
            if not self.authorize():return
            url=urlsplit(self.path);path=url.path
            if path=="/":
                self.reply(html,"text/html; charset=utf-8")
            elif path=="/api/status":
                worker,preferred=observer_query(url.query)
                d=status(root,worker,parse_qs(url.query).get("history_rev",[None])[0],observe=parse_qs(url.query).get("observe",["1"])[0]!="0",preferred=preferred);d["play"]=ctl.state();self.json_reply(d)
            elif path=="/api/export":
                worker,preferred=observer_query(url.query)
                mode=parse_qs(url.query).get("mode",["compact"])[0]
                if mode not in ("compact","full","full-json"):self.send_error(400);return
                # One compact export by default; full archive is compressed.
                with tempfile.SpooledTemporaryFile(max_size=512*1024,mode="w+b") as output:
                    try:
                        snapshot=status(root,worker,observe=False,preferred=preferred,detailed=mode!="compact",include_live=mode!="compact")
                        play=ctl.state()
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
            elif path=="/api/play/frame":
                frame=ctl.frame(parse_qs(url.query).get("session",[None])[0])
                if frame:self.reply(frame,"image/jpeg")
                else:self.send_error(404)
            else:self.send_error(404)

        def do_POST(self):
            if not self.authorize():return
            if self.headers.get("X-Antiyoy-Token")!=ctl.control_token:
                self.send_error(403);return
            try:
                length=int(self.headers.get("Content-Length","0"))
                if not 0<=length<=16384 or self.headers.get("Content-Type","").split(";")[0]!="application/json":
                    self.send_error(400);return
                data=json.loads(self.rfile.read(length) or b"{}")
                if not isinstance(data,dict):raise ValueError("Invalid request")
                path=urlsplit(self.path).path
                if path=="/api/profile":profiles.save(root,data.get("profile"))
                elif path=="/api/resources":
                    with resource_lock:result=resources.save_control(root,data.get("resources"))
                    self.json_reply({"ok":True,"resources":result});return
                elif path=="/api/play/pause":ctl.pause()
                elif path=="/api/play/start":ctl.start(data)
                elif path=="/api/play/resume":ctl.resume()
                elif path=="/api/play/input":ctl.input(data.get("events"),data.get("session"))
                else:self.send_error(404);return
                self.json_reply({"ok":True})
            except (ValueError,OSError) as exc:self.json_reply({"error":str(exc)},400)
        def log_message(self, fmt, *args):
            pass
    class Server(ThreadingHTTPServer):
        def server_close(self):
            if bot:bot.close()
            ctl.close()
            super().server_close()
    httpd=None
    try:
        httpd=Server(("0.0.0.0" if lan else "127.0.0.1",port),Handler)
        httpd.lan_interfaces=access.interfaces
        if ssl_context:httpd.socket=ssl_context.wrap_socket(httpd.socket,server_side=True)
        if telegram_token:
            from telegram_bot import Bot
            bot=Bot(root,telegram_token,ctl,bot_snapshot,resource_lock,reset=telegram_reset)
            bot.start()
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
    parser.add_argument("--lan",action="store_true",help="allow authenticated clients from directly connected private IPv4 networks")
    parser.add_argument("--tls-cert",type=Path,help="PEM certificate for HTTPS (optional)")
    parser.add_argument("--tls-key",type=Path,help="PEM private key for HTTPS")
    parser.add_argument("--telegram",action="store_true",help="enable Telegram bot in this monitor; token from ANTIYOY_TELEGRAM_TOKEN or private prompt")
    parser.add_argument("--telegram-reset-owner",action="store_true",help="pair a new Telegram owner (requires --telegram)")
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error("port must be 1024..65535")
    if bool(args.tls_cert)!=bool(args.tls_key):parser.error("Use --tls-cert and --tls-key together")
    if args.telegram_reset_owner and not args.telegram:parser.error("--telegram-reset-owner requires --telegram")
    password=None;token=None
    if args.lan:
        password=os.environ.get("ANTIYOY_LAN_PASSWORD") or getpass.getpass("Пароль доступа из LAN (минимум 12 символов): ")
        if len(password)<12:parser.error("LAN password must contain at least 12 characters")
    if args.telegram:
        from telegram_bot import TOKEN_RE
        token=os.environ.get("ANTIYOY_TELEGRAM_TOKEN") or getpass.getpass("Токен Telegram-бота (@BotFather): ")
        if not TOKEN_RE.fullmatch(token):parser.error("Invalid Telegram bot token")
    tls=(args.tls_cert,args.tls_key) if args.tls_cert else None
    with server(args.data_dir.expanduser().resolve(),args.port,lan=args.lan,password=password,tls=tls,telegram_token=token,telegram_reset=args.telegram_reset_owner) as httpd:
        scheme="https" if tls else "http"
        url = f"{scheme}://127.0.0.1:{httpd.server_port}"
        print(f"Antiyoy self-play monitor: {url}\nCtrl+C closes any browser match and resumes training.", flush=True)
        if args.lan:
            print("LAN: логин antiyoy. Адреса для телефона и других устройств:",flush=True)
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
