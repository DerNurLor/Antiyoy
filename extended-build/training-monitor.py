#!/usr/bin/env python3
"""Local Antiyoy self-play dashboard and interactive browser match controller."""
import argparse
import fcntl
import importlib.util
import json
import training_profile as profiles
import benchmark
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, parse_qs

HERE = Path(__file__).resolve().parent
LIMIT = 2 * 1024 * 1024
spec = importlib.util.spec_from_file_location("browser_control", HERE/"browser-control.py")
browser_control = importlib.util.module_from_spec(spec)
spec.loader.exec_module(browser_control)


def read_json(path, default=None):
    try:
        with path.open("rb") as f:
            data = f.read(LIMIT + 1)
        if len(data) <= LIMIT:
            value = json.loads(data)
            if isinstance(value, dict):
                return value
    except (OSError, ValueError):
        pass
    return default


def latest_history(root, count=120):
    """Bound disk reads for months-long experiments."""
    try:
        with (root / "history.jsonl").open("rb") as f:
            end = f.seek(0, 2)
            offset = max(0, end - 512 * 1024)
            f.seek(offset)
            if offset:
                f.readline()
            lines = f.read().splitlines()
        result = []
        for line in reversed(lines):
            try:
                entry = json.loads(line)
            except ValueError:
                continue
            if isinstance(entry, dict) and entry.get("event") == "completed":
                result.append(entry)
                if len(result) >= count:
                    break
        return list(reversed(result))
    except OSError:
        return []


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


def status(root, worker=None):
    try:
        # A visible browser tab renews this lease; Java reads only while the lease is fresh.
        (root / ".monitor-heartbeat").touch()
    except OSError:
        pass
    now = int(time.time() * 1000)
    state = read_json(root / "state.json", {})
    history = latest_history(root)
    running = lock_active(root)
    active = state.get("active")
    name = active or (history[-1].get("run") if history else None)
    run = safe_run(root, name)
    live = read_json(run / "live.json") if run else None
    progress = read_json(run / "progress.json", {}) if run else {}
    config = read_json(run / "config.json", {}) if run else {}
    parallel=read_json(run/"parallel.json",{}) if run else {}
    if parallel and worker is not None and type(worker) is int and 0<=worker<min(16,parallel.get("workers",0)):
        selected=read_json(run/"workers"/str(worker)/"live.json")
        if selected and selected.get("cells"):
            live=dict(selected,worker=worker,ppo_games=parallel.get("games",0),ppo_samples=parallel.get("samples",0),loss=parallel.get("loss"))
    actual_live = bool(running and active and live and isinstance(live.get("timestamp_ms"), int)
                       and -1000 <= now - live["timestamp_ms"] <= 5000)
    try: profile=profiles.load(root);profile_error=None
    except (ValueError,OSError) as exc:profile=profiles.preset();profile_error=str(exc)
    suite=state.get("benchmark_id")
    bench=read_json(root/"benchmarks"/suite/"index.json",{}) if benchmark.valid_id(suite) else {}
    league_suite=config.get("benchmark_id") if config.get("league") else suite
    league_data=read_json(root/"leagues"/league_suite/"index.json",{}) if benchmark.valid_id(league_suite) else {}
    return dict(league=league_data,parallel=parallel,benchmark=bench,profile=profile,profile_error=profile_error,presets={name:profiles.preset(name) for name in profiles.WEIGHTS},now_ms=now, running=running, live_fresh=actual_live, state=state,
                active_run=active, viewed_run=name, config=config, progress=progress,
                live=live, history=history)


def server(root, port):
    root.mkdir(parents=True, exist_ok=True)
    html = (HERE / "training-monitor.html").read_bytes()
    ctl = browser_control.Controller(root)
    class Handler(BaseHTTPRequestHandler):
        def allowed(self):
            hosts=("127.0.0.1:"+str(self.server.server_port),"localhost:"+str(self.server.server_port))
            if self.headers.get("Host","").lower() not in hosts:return False
            origin=self.headers.get("Origin")
            return not origin or origin in tuple("http://"+host for host in hosts)

        def reply(self,payload,content_type,code=200):
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src 'self' blob:; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'")
            self.end_headers()
            try:self.wfile.write(payload)
            except (BrokenPipeError,ConnectionResetError):pass

        def json_reply(self,data,code=200):
            self.reply(json.dumps(data,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode(),"application/json; charset=utf-8",code)

        def do_GET(self):
            if not self.allowed():self.send_error(403);return
            url=urlsplit(self.path);path=url.path
            if path=="/":
                self.reply(html,"text/html; charset=utf-8")
            elif path=="/api/status":
                try:worker=int(parse_qs(url.query).get("worker",["0"])[0])
                except ValueError:worker=0
                d=status(root,worker);d["play"]=ctl.state();self.json_reply(d)
            elif path=="/api/play/frame":
                frame=ctl.frame()
                if frame:self.reply(frame,"image/jpeg")
                else:self.send_error(404)
            else:self.send_error(404)

        def do_POST(self):
            if not self.allowed() or self.headers.get("X-Antiyoy-Token")!=ctl.control_token:
                self.send_error(403);return
            try:
                length=int(self.headers.get("Content-Length","0"))
                if not 0<=length<=16384 or self.headers.get("Content-Type","").split(";")[0]!="application/json":
                    self.send_error(400);return
                data=json.loads(self.rfile.read(length) or b"{}")
                if not isinstance(data,dict):raise ValueError("Invalid request")
                path=urlsplit(self.path).path
                if path=="/api/profile":profiles.save(root,data.get("profile"))
                elif path=="/api/play/pause":ctl.pause()
                elif path=="/api/play/start":ctl.start(data)
                elif path=="/api/play/resume":ctl.resume()
                elif path=="/api/play/input":ctl.input(data.get("events"))
                else:self.send_error(404);return
                self.json_reply({"ok":True})
            except (ValueError,OSError) as exc:self.json_reply({"error":str(exc)},400)
        def log_message(self, fmt, *args):
            pass
    class Server(ThreadingHTTPServer):
        def server_close(self):
            ctl.close()
            super().server_close()
    try:
        return Server(("127.0.0.1",port),Handler)
    except Exception:
        ctl.close();raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=Path.home()/".local/share/antiyoy-training")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--open", action="store_true", help="open default browser")
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error("port must be 1024..65535")
    with server(args.data_dir.expanduser().resolve(), args.port) as httpd:
        url = f"http://127.0.0.1:{httpd.server_port}"
        print(f"Antiyoy self-play monitor: {url}\nCtrl+C closes any browser match and resumes training.", flush=True)
        if args.open:
            import webbrowser
            webbrowser.open(url)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
