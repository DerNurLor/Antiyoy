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
import sys
import threading
import time
import benchmark
import native_bootstrap
import human_replay

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
PLAY_PROTOCOL = 6
SEARCH_BUDGETS=(0,16,48)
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
        self.launch_owned_pause = False
        self.startup_deadline = None
        self.error = None
        self.model = None
        self.model_hash = None
        self.model_source = None
        self.expected_policy_format = None
        self.search_budget = 0
        self.generation = 0
        self.thread = threading.Thread(target=self.renew, daemon=True)
        self.thread.start()

    def renew(self):
        while not self.done.wait(1):
            with self.lock:
                self.observe_process()
                if self.token:
                    try:
                        if self.request.read_text().strip() == self.token:
                            os.utime(self.request, None)
                    except OSError:
                        pass
                if self.session and self.process and self.process.poll() is None:
                    try:(self.session/"lease").touch()
                    except OSError:pass

    def release_launch_pause(self):
        # Only release the lease acquired by this launch, never a user's
        # explicit pause. A failed unlink stops renewal so the lease expires.
        if not self.launch_owned_pause:return
        self.launch_owned_pause=False
        if not self.token:return
        try:
            if self.request.read_text().strip()==self.token:self.request.unlink()
        except FileNotFoundError:pass
        except OSError as exc:
            self.error=(self.error or "")+f" Не удалось удалить паузу; она истечёт автоматически: {exc}"
        self.token=None

    def observe_process(self):
        """Check startup even with no browser/status requests."""
        if self.process is None:return
        if self.process.poll() is not None:
            code=self.process.returncode
            self.stop_game()
            self.error=self.error or f"Игра завершилась (код {code}). Можно начать новую партию."
            self.release_launch_pause()
        elif self.startup_deadline is not None:
            if self.verified_game():self.startup_deadline=None
            elif self.process is not None and time.monotonic()>=self.startup_deadline:
                self.error="Игровой движок не подтвердил запуск вовремя."
                self.stop_game()
                self.release_launch_pause()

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

    def selected_path(self, source):
        if isinstance(source,str) and source.startswith("league:"):
            sha=source[7:]
            suite=(read(self.root/"state.json",{}) or {}).get("benchmark_id")
            if not benchmark.valid_id(suite) or len(sha)!=64 or any(c not in "0123456789abcdef" for c in sha):raise ValueError("Недопустимая модель лиги")
            d=read(self.root/"leagues"/suite/"index.json",{}) or {}
            if sha not in d.get("ratings",{}):raise ValueError("Модель не участвует в лиге")
            path=self.root/"benchmarks"/suite/"models"/(sha+".bin")
            if not path.is_file() or weights.model_hash(path)!=sha:raise ValueError("Повреждена модель лиги")
        elif source in benchmark.KINDS:
            suite=(read(self.root/"state.json",{}) or {}).get("benchmark_id")
            if not benchmark.valid_id(suite):raise ValueError("Нет проверенного контрольного рейтинга")
            index=read(self.root/"benchmarks"/suite/"index.json",{}) or {}
            record=index.get("records",{}).get(source,{})
            sha=record.get("sha256")
            if not isinstance(sha,str) or len(sha)!=64 or any(c not in "0123456789abcdef" for c in sha):
                raise ValueError("Нет модели в выбранной категории")
            path=self.root/"benchmarks"/suite/"models"/(sha+".bin")
            if not path.is_file() or weights.model_hash(path)!=sha:raise ValueError("Повреждён checkpoint рейтинга")
        else:path = self.root/"champion.bin" if source == "champion" else self.snapshot()
        if not path.is_file():
            raise ValueError(f"Выбранная модель отсутствует: {path.name}. Автоматическая подмена отключена.")
        return path

    def verified_game(self):
        # The Java process, not the Python copy operation, must attest to loaded weights.
        if not self.session or not self.process or self.process.poll() is not None:
            return None
        game = read(self.session/"game.json")
        if game is None:
            return None
        fields=("policy_decisions","ai_decisions","spatial_decisions","executed_actions","end_turns","invalid_actions",
                "search_calls","search_nodes","search_simulations","search_opponent_nodes","search_reply_nodes","search_changed","search_fallbacks","search_errors","search_nanos","search_max_depth")
        if (not isinstance(game, dict) or game.get("play_protocol") != PLAY_PROTOCOL
                or game.get("loaded_model_sha256") != self.model_hash
                or game.get("model_verified") is not True or game.get("policy_format") != self.expected_policy_format
                or game.get("neural_bots") != game.get("bots")
                or any(type(game.get(k)) is not int or game[k] < 0 for k in fields)
                or game["policy_decisions"] != game["ai_decisions"] + game["spatial_decisions"]
                or game["executed_actions"] + game["end_turns"] > game["ai_decisions"]
                or game["invalid_actions"] != 0
                or type(game.get("search_budget")) is not int or game["search_budget"] != self.search_budget
                or type(game.get("search_eligible")) is not bool
                or game["search_calls"] > game["ai_decisions"]
                or game["search_nodes"] > game["search_calls"]*self.search_budget
                or game["search_simulations"] > game["search_calls"]*self.search_budget
                or game["search_opponent_nodes"] > game["search_nodes"]
                or game["search_reply_nodes"] > game["search_nodes"]
                or game["search_changed"]+game["search_fallbacks"] > game["search_calls"]
                or game["search_errors"] > game["search_fallbacks"]
                or game["search_max_depth"] > 5
                or not self.search_budget and any(game[k] for k in fields[6:])):
            self.error = "Движок не подтвердил точную модель. Партия остановлена; обнови и перезапусти тренер и монитор."
            self.stop_game()
            self.release_launch_pause()
            return None
        return game

    def state(self):
        with self.lock:
            self.observe_process()
            game=self.verified_game()
            return {"requested":bool(self.token),"paused":self.paused(),"launching":self.launching,
                    "playing":bool(self.process),"session":self.session.name if self.session else None,
                    "frame":bool(game and self.session and (self.session/"frame.jpg").is_file()),
                    "game":game,"model":self.model,"model_sha256":self.model_hash,"model_source":self.model_source,
                    "model_verified":game is not None,"error":self.error,
                    "control_token":self.control_token}

    def pause(self):
        with self.lock:
            self.request_pause()
            self.launch_owned_pause=False

    def start(self, options):
        source=options.get("model","champion")
        size=options.get("size",2);bots=options.get("bots",1)
        rules=options.get("rules","classic");diplomacy=options.get("diplomacy",False);fog=options.get("fog",False)
        if rules not in ("classic","extended") or type(diplomacy) is not bool or type(fog) is not bool:raise ValueError("Invalid game rules")
        if diplomacy:raise ValueError("Neural diplomacy is not implemented")
        search=options.get("search",0)
        if type(search) is not int or search not in SEARCH_BUDGETS:raise ValueError("Invalid MCTS budget")
        if search and (rules!="classic" or fog):raise ValueError("MCTS пока доступен только с обычными правилами без тумана войны")
        if (source not in ("champion","current",*benchmark.KINDS) and not (isinstance(source,str) and source.startswith("league:"))) or type(size) is not int or size not in (1,2,4,9,16) or type(bots) is not int or not 1<=bots<=human_replay.MAX_OPPONENTS:
            raise ValueError("Invalid match options")
        with self.lock:
            self.observe_process()
            if self.launching or (self.process and self.process.poll() is None):
                raise ValueError("A browser match is already active")
            self.launch_owned_pause=not self.token
            self.request_pause()
            self.launching=True;self.error=None;self.model=source;self.model_hash=None;self.model_source=None
            self.session=None;self.search_budget=search
            self.generation+=1;generation=self.generation
            threading.Thread(target=self.launch,args=(source,size,bots,generation,rules,diplomacy,fog,search),daemon=True).start()

    def launch(self,source,size,bots,generation,rules,diplomacy,fog,search=0):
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
                if active_training(root):
                    try:
                        import resource_plan
                        available=int(next(x.split()[1] for x in Path("/proc/meminfo").read_text().splitlines() if x.startswith("MemAvailable:")))//1024
                        if resource_plan.effective_available_mib(available)<1536:raise RuntimeError("Недостаточно RAM для отдельной игры. Уменьши число воркеров или останови обучение.")
                    except (OSError,StopIteration,ValueError):pass
                path=self.selected_path(source)
                expected=weights.model_hash(path)
                session=root/"play-sessions"/secrets.token_hex(10)
                session.mkdir(parents=True)
                model=session/"model.bin";self.model_hash=weights.copy_model(path,model)
                self.expected_policy_format="AYN5" if model.read_bytes()[:4]==b"AYN5" else "AYN4"
                if self.model_hash != expected:
                    raise RuntimeError("Выбранная модель изменилась во время копирования")
                self.model_source=str(path.relative_to(root))
                (session/"input.log").touch();(session/"lease").touch()
                self.session=session
                seed=secrets.randbelow(99000000)+1
                args=[str(session),str(model),str(size),str(bots),str(seed),rules,str(diplomacy).lower(),str(fog).lower()]
                runtime=root/".play-runtime"
                cp=None;java=None
                try:
                    candidate=(runtime/"classpath.txt").read_text().strip()
                    executable=(runtime/"java.txt").read_text().strip()
                    protocol=(runtime/"protocol.txt").read_text().strip()
                    if active_training(root) and protocol==str(PLAY_PROTOCOL) and Path(executable).is_file() and any((Path(p)/"yio/tro/antiyoy/BrowserPlayLauncher.class").is_file() for p in candidate.split(os.pathsep)):
                        cp=candidate;java=executable
                except OSError:pass
                if cp:
                    native_dir=native_bootstrap.prepare(cp,session/"native-lwjgl")
                    options=native_bootstrap.jvm_args(session/"tmp",native_dir)
                    cmd=[java,"-Xmx1g","-Djava.awt.headless=true",*options,"-cp",cp,"yio.tro.antiyoy.BrowserPlayLauncher"]+args
                elif active_training(root):
                    raise RuntimeError("Тренер запущен со старым или неподтверждённым браузерным движком. Останови обучение, обнови ветку и запусти тренер заново.")
                else:
                    gradle=shutil.which("gradle")
                    if not gradle:raise RuntimeError("Gradle не найден")
                    cmd=[gradle,"--no-daemon","--project-dir",str(HERE/"desktop-build"),"-PantiyoyRoot="+str(REPO),
                         "-PplayDir="+args[0],"-PplayModel="+args[1],"-PplaySize="+args[2],"-PplayBots="+args[3],"-PplaySeed="+args[4],"-PplayRules="+args[5],"-PplayDiplomacy="+args[6],"-PplayFog="+args[7],"browserPlay"]
                if not shutil.which("xvfb-run"):raise RuntimeError("Нужен xvfb-run (xorg-server-xvfb)")
                env=os.environ.copy();env.setdefault("LIBGL_ALWAYS_SOFTWARE","1");env["ALSOFT_DRIVERS"]="null"
                env["ANTIYOY_PLAY_MODEL_SHA256"]=self.model_hash
                env["ANTIYOY_PLAY_SEARCH"]=str(search)
                with (session/"game.log").open("wb") as out:
                    wrapped=[sys.executable,str(HERE/"process_guard.py"),str(os.getpid()),"xvfb-run","-a",*cmd]
                    self.process=subprocess.Popen(wrapped,cwd=REPO/"assets",env=env,stdout=out,stderr=subprocess.STDOUT,start_new_session=True)
                self.startup_deadline=time.monotonic()+120
                self.launching=False
        except Exception as exc:
            with self.lock:
                if generation==self.generation:
                    self.error=str(exc);self.launching=False
                    self.release_launch_pause()

    def input(self, events, session=None):
        if not isinstance(events,list) or len(events)>64:
            raise ValueError("Too many input events")
        lines=[]
        for e in events:
            if not isinstance(e,list) or len(e)!=4 or any(type(x) is not int for x in e):raise ValueError("Invalid input")
            t,p,x,y=e
            if not 0<=t<=6 or not 0<=p<=7 or not -1<=x<=539 or not 0<=y<=899:raise ValueError("Invalid input coordinates")
            lines.append(" ".join(str(a) for a in e)+"\n")
        with self.lock:
            if session is not None and (not self.session or session!=self.session.name):raise ValueError("Игровая сессия изменилась")
            if not self.verified_game():raise ValueError("Нет подтверждённой игровой партии")
            with (self.session/"input.log").open("ab") as f:f.write("".join(lines).encode("ascii"))

    def frame(self,session=None):
        with self.lock:
            if session is not None and (not self.session or session!=self.session.name):return None
            if not self.verified_game():return None
            try:
                path=self.session/"frame.jpg"
                if path.stat().st_size>4*1024*1024:return None
                return path.read_bytes()
            except OSError:return None

    def stop_game(self):
        self.generation+=1;self.launching=False;self.startup_deadline=None
        p=self.process;self.process=None
        if p and p.poll() is None:
            try:
                # Give the Java render thread time to commit an abandoned/result manifest.
                if self.session:(self.session/"stop").touch()
                try:p.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    os.killpg(p.pid,signal.SIGTERM)
                    p.wait(timeout=5)
            except ProcessLookupError:pass
            except subprocess.TimeoutExpired:
                try:os.killpg(p.pid,signal.SIGKILL)
                except ProcessLookupError:pass
                p.wait(timeout=5)
        if self.session:
            shutil.rmtree(self.session/"native-lwjgl",ignore_errors=True)
            shutil.rmtree(self.session/"tmp",ignore_errors=True)

    def resume(self):
        with self.lock:
            self.stop_game()
            if self.token:
                try:
                    if self.request.read_text().strip()==self.token:self.request.unlink()
                except FileNotFoundError:pass
                # Preserve the token on an unexpected I/O error, so the caller
                # can retry rather than falsely reporting a released pause.
            self.token=None;self.launch_owned_pause=False;self.error=None;self.session=None;self.model=None;self.model_hash=None;self.model_source=None;self.search_budget=0

    def close(self):
        self.done.set()
        try:self.resume()
        finally:self.owner.close()
