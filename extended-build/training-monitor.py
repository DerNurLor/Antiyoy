#!/usr/bin/env python3
"""Read-only, on-demand Antiyoy self-play dashboard; Python standard library only."""
import argparse
import fcntl
import json
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
LIMIT = 2 * 1024 * 1024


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


def status(root):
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
    actual_live = bool(running and active and live and isinstance(live.get("timestamp_ms"), int)
                       and -1000 <= now - live["timestamp_ms"] <= 5000)
    return dict(now_ms=now, running=running, live_fresh=actual_live, state=state,
                active_run=active, viewed_run=name, config=config, progress=progress,
                live=live, history=history)


def server(root, port):
    root.mkdir(parents=True, exist_ok=True)
    html = (HERE / "training-monitor.html").read_bytes()
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            # Loopback only, prevent DNS rebinding / cross-origin reads.
            if self.headers.get("Host", "").lower() not in ("127.0.0.1:" + str(self.server.server_port),
                                                            "localhost:" + str(self.server.server_port)):
                self.send_error(403)
                return
            origin = self.headers.get("Origin")
            if origin and origin not in ("http://127.0.0.1:" + str(self.server.server_port),
                                          "http://localhost:" + str(self.server.server_port)):
                self.send_error(403)
                return
            path = urlsplit(self.path).path
            if path == "/":
                payload, content_type = html, "text/html; charset=utf-8"
            elif path == "/api/status":
                payload = json.dumps(status(root), ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()
                content_type = "application/json; charset=utf-8"
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(payload)
        def log_message(self, fmt, *args):
            pass
    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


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
        print(f"Antiyoy self-play monitor: {url}\nCtrl+C closes monitor only. Training continues independently.", flush=True)
        if args.open:
            import webbrowser
            webbrowser.open(url)
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
