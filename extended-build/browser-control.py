"""Private training pause and browser-play session lifecycle."""
import fcntl
import importlib.util
import json
import os
from pathlib import Path
import secrets
import shutil
import signal
import subprocess
import threading
import time

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
spec = importlib.util.spec_from_file_location("training_weights", HERE/"train-forever.py")
weights = importlib.util.module_from_spec(spec)
spec.loader.exec_module(weights)


def read(path, default=None):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


def active_training(root):
    try:
        with (root/".lock").open("rb") as f:
            try: fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError: return True
    except OSError:
        pass
    return False


class Controller:
    def __init__(self, root):
        self.root = root
        self.request = root/".play-pause"
        self.ack = root/".play-pause-ack.json"
        self.control_token = secrets.token_hex(32)
        self.token = None
        self.lock = threading.RLock()
        self.owner = (root/".monitor-control.lock").open("a")
        try:
            fcntl.flock(self.owner, fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            self.owner.close()
            raise RuntimeError("Another monitor is already running for this training directory.")
        self.done = threading.Event()
        self.process = None
        self.session = None
        self.launching = False
        self.error = None
        self.model = None
        self.model_hash = None
        self.generation = 0
        self.thread = threading.Thread(target=self.renew, daemon=True)
        self.thread.start()

    def renew(self):
        while not self.done.wait(1):
            with self.lock:
                if self.token:
                    try:
                        if self.request.read_text().strip() == self.token:
                            os.utime(self.request, None)
                    except OSError:
                        pass
                if self.session and self.process and self.process.poll() is None:
                    try:(self.session/"lease").touch()
                    except OSError:pass

    def request_pause(self):
        if not self.token:
            token = secrets.token_hex(16)
            weights.atomic_write(self.request, token.encode())
            self.token = token
        self.error = None

    def paused(self):
        if not self.token:
            return False
        return not active_training(self.root) or (read(self.ack,{}) or {}).get("token") == self.token

    def snapshot(self):
        ack = read(self.ack,{}) or {}
        run = ack.get("run")
        if ack.get("token")==self.token and isinstance(run,str) and run not in (".","..") and Path(run).name==run:
            return self.root/"runs"/run/"paused-policy.bin"
        # Stopped or between cycles: use the last published working weights.
        state=read(self.root/"state.json",{}) or {}
        active=state.get("active")
        if not active_training(self.root) and isinstance(active,str) and active not in (".","..") and Path(active).name==active:
            p=self.root/"runs"/active/"progress-policy.bin"
            if p.is_file():return p
        return self.root/"working-policy.bin"

    def state(self):
        with self.lock:
            if self.process is not None and self.process.poll() is not None:
                if not self.error:
                    code=self.process.returncode
                    self.error=f"Игра завершилась (код {code}). Можно продолжить обучение или начать новую партию."
                self.process=None
            game=read(self.session/"game.json") if self.session else None
            return {"requested":bool(self.token),"paused":self.paused(),"launching":self.launching,
                    "playing":bool(self.process),"session":self.session.name if self.session else None,
                    "frame":bool(self.process and self.session and (self.session/"frame.jpg").is_file()),
                    "game":game,"model":self.model,"model_sha256":self.model_hash,"error":self.error,
                    "control_token":self.control_token}

    def pause(self):
        with self.lock:
            self.request_pause()

    def start(self, options):
        source=options.get("model","champion")
        size=options.get("size",2);bots=options.get("bots",1)
        rules=options.get("rules","classic");diplomacy=options.get("diplomacy",False);fog=options.get("fog",False)
        if rules not in ("classic","extended") or type(diplomacy) is not bool or type(fog) is not bool:raise ValueError("Invalid game rules")
        if diplomacy:raise ValueError("Neural diplomacy is not implemented")
        if source not in ("champion","current") or type(size) is not int or size not in (1,2,4,9,16) or type(bots) is not int or not 1<=bots<=5:
            raise ValueError("Invalid match options")
        with self.lock:
            if self.launching or (self.process and self.process.poll() is None):
                raise ValueError("A browser match is already active")
            self.request_pause()
            self.launching=True;self.error=None;self.model=source;self.model_hash=None
            self.session=None
            self.generation+=1;generation=self.generation
            threading.Thread(target=self.launch,args=(source,size,bots,generation,rules,diplomacy,fog),daemon=True).start()

    def launch(self,source,size,bots,generation,rules,diplomacy,fog):
        try:
            deadline=time.monotonic()+180
            while True:
                with self.lock:
                    if generation!=self.generation or self.done.is_set():return
                    if self.paused():break
                if time.monotonic()>deadline:raise RuntimeError("Тренер не подтвердил паузу. Обнови и перезапусти обучение.")
                time.sleep(.15)
            with self.lock:
                if generation!=self.generation or self.done.is_set():return
                root=self.root
                path=root/"champion.bin" if source=="champion" else self.snapshot()
                if not path.is_file():
                    if source=="current":path=root/"champion.bin"
                    if not path.is_file():path=REPO/"assets/ai/neural-policy.bin"
                session=root/"play-sessions"/secrets.token_hex(10)
                session.mkdir(parents=True)
                model=session/"model.bin";self.model_hash=weights.copy_model(path,model)
                (session/"input.log").touch();(session/"lease").touch()
                self.session=session
                seed=secrets.randbelow(99000000)+1
                args=[str(session),str(model),str(size),str(bots),str(seed),rules,str(diplomacy).lower(),str(fog).lower()]
                runtime=root/".play-runtime"
                cp=None;java=None
                try:
                    candidate=(runtime/"classpath.txt").read_text().strip()
                    executable=(runtime/"java.txt").read_text().strip()
                    if Path(executable).is_file() and any((Path(p)/"yio/tro/antiyoy/BrowserPlayLauncher.class").is_file() for p in candidate.split(os.pathsep)):
                        cp=candidate;java=executable
                except OSError:pass
                if cp:
                    cmd=[java,"-Xmx1g","-Djava.awt.headless=true","-cp",cp,"yio.tro.antiyoy.BrowserPlayLauncher"]+args
                elif active_training(root):
                    raise RuntimeError("Тренер запущен без новой версии браузерного движка. Останови его и обнови проект.")
                else:
                    gradle=shutil.which("gradle")
                    if not gradle:raise RuntimeError("Gradle не найден")
                    cmd=[gradle,"--no-daemon","--project-dir",str(HERE/"desktop-build"),"-PantiyoyRoot="+str(REPO),
                         "-PplayDir="+args[0],"-PplayModel="+args[1],"-PplaySize="+args[2],"-PplayBots="+args[3],"-PplaySeed="+args[4],"-PplayRules="+args[5],"-PplayDiplomacy="+args[6],"-PplayFog="+args[7],"browserPlay"]
                if not shutil.which("xvfb-run"):raise RuntimeError("Нужен xvfb-run (xorg-server-xvfb)")
                env=os.environ.copy();env.setdefault("LIBGL_ALWAYS_SOFTWARE","1");env["ALSOFT_DRIVERS"]="null"
                with (session/"game.log").open("wb") as out:
                    self.process=subprocess.Popen(["xvfb-run","-a"]+cmd,cwd=REPO/"assets",env=env,stdout=out,stderr=subprocess.STDOUT,start_new_session=True)
                self.launching=False
        except Exception as exc:
            with self.lock:
                if generation==self.generation:
                    self.error=str(exc);self.launching=False

    def input(self, events):
        if not isinstance(events,list) or len(events)>64:
            raise ValueError("Too many input events")
        lines=[]
        for e in events:
            if not isinstance(e,list) or len(e)!=4 or any(type(x) is not int for x in e):raise ValueError("Invalid input")
            t,p,x,y=e
            if not 0<=t<=6 or not 0<=p<=7 or not -1<=x<=539 or not 0<=y<=899:raise ValueError("Invalid input coordinates")
            lines.append(" ".join(str(a) for a in e)+"\n")
        with self.lock:
            if not self.process or self.process.poll() is not None or not self.session:return
            with (self.session/"input.log").open("ab") as f:f.write("".join(lines).encode("ascii"))

    def frame(self):
        with self.lock:
            if not self.session or not self.process or self.process.poll() is not None:return None
            try:
                path=self.session/"frame.jpg"
                if path.stat().st_size>4*1024*1024:return None
                return path.read_bytes()
            except OSError:return None

    def stop_game(self):
        self.generation+=1;self.launching=False
        p=self.process;self.process=None
        if p and p.poll() is None:
            try:
                os.killpg(p.pid,signal.SIGTERM)
                p.wait(timeout=5)
            except ProcessLookupError:pass
            except subprocess.TimeoutExpired:
                try:os.killpg(p.pid,signal.SIGKILL)
                except ProcessLookupError:pass
                p.wait(timeout=5)

    def resume(self):
        with self.lock:
            self.stop_game()
            if self.token:
                try:
                    if self.request.read_text().strip()==self.token:self.request.unlink()
                except OSError:pass
            self.token=None;self.error=None;self.session=None

    def close(self):
        self.done.set()
        try:self.resume()
        finally:self.owner.close()
