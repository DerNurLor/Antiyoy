#!/usr/bin/env python3
"""Continuous local Antiyoy training. The engine is the existing Java trainer, not a simulator."""
import argparse
import datetime as dt
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import secrets
import shutil
import signal
import struct
import subprocess
import sys
import time
import zlib
import training_profile as profiles

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
LEGACY_SIZE = 21864
MODEL_INPUTS = 64 + 16 * 52
PREVIOUS_SIZE = 24 + 4*((MODEL_INPUTS+1)*64+(64+1)*20)
MODEL_SIZE = PREVIOUS_SIZE + 4*(24*(64+60)+24+24)


def model_hash(path):
    data = Path(path).read_bytes()
    formats={LEGACY_SIZE:(0x41594E32,64,64,19),PREVIOUS_SIZE:(0x41594E33,MODEL_INPUTS,64,19),MODEL_SIZE:(0x41594E34,MODEL_INPUTS,64,19)}
    if len(data) not in formats or struct.unpack(">4I", data[:16]) != formats[len(data)]:
        raise ValueError(f"Incorrect AYN2/AYN3/AYN4 model format: {path}")
    if zlib.crc32(data[16:-8]) != struct.unpack(">Q", data[-8:])[0]:
        raise ValueError(f"Invalid model checksum: {path}")
    if not all(math.isfinite(x[0]) for x in struct.iter_unpack(">f", data[16:-8])):
        raise ValueError(f"Nonfinite model weights: {path}")
    return hashlib.sha256(data).hexdigest()


def atomic_write(path, data):
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("wb") as file:
        file.write(data)
        file.flush()
        os.fsync(file.fileno())
    os.replace(tmp, path)


def copy_model(src, dst):
    model_hash(src)
    atomic_write(dst, Path(src).read_bytes())
    return model_hash(dst)


def save_json(path, value):
    atomic_write(path, (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode())


def read_json(path):
    return json.loads(Path(path).read_text())


def record(root, value):
    value["time"] = dt.datetime.now(dt.timezone.utc).isoformat()
    with (root / "history.jsonl").open("a", encoding="utf-8") as file:
        file.write(json.dumps(value, ensure_ascii=False) + "\n")
        file.flush()
        os.fsync(file.fileno())
    print(json.dumps(value, ensure_ascii=False), flush=True)


def game_objective(m):
    return m["wins_by_territory"] / m["matches"] + m["model_mean_territory"] - m["baseline_mean_territory"]


def objective(m):
    return game_objective(m) + .65*(m.get("model_mean_quality",0)-m.get("baseline_mean_quality",0))


def promotion(report):
    """Compare both models on the same held-out maps, AND in a separate seat-swapped duel.
    A noisy or weaker candidate can continue learning but never silently overwrite the champion.
    """
    duel = report["head_to_head"]
    current = report["heldout_trained"]
    incumbent = report["heldout_reference"]
    if duel is None or duel["model_seats"] != duel["baseline_seats"]:
        raise ValueError("Missing or unequal direct evaluation")
    for result in (duel, current, incumbent):
        if result["matches"] <= 0 or result["wins_by_territory"] + result["opponent_wins"] + result["ties"] != result["matches"]:
            raise ValueError("Invalid evaluation counts")
    if current["matches"] != incumbent["matches"] or current["matches"] != duel["matches"]:
        raise ValueError("Mismatched evaluation series")
    wins, losses = duel["wins_by_territory"], duel["opponent_wins"]
    # Conservative acceptance gate. Not a statistical proof of superiority.
    wins_ok = wins >= losses + max(2, math.ceil(.04 * duel["matches"]))
    territory_ok = duel["model_mean_territory"] >= duel["baseline_mean_territory"] + .01
    benchmark_ok = objective(current) >= objective(incumbent) - .05
    accepted = wins_ok and territory_ok and benchmark_ok
    extra = {}
    if all("model_mean_quality" in m and "baseline_mean_quality" in m for m in (duel,current,incumbent)):
        q_duel=duel["model_mean_quality"]-duel["baseline_mean_quality"]
        q_bench=current["model_mean_quality"]-incumbent["model_mean_quality"]
        territory_delta=duel["model_mean_territory"]-duel["baseline_mean_territory"]
        competitive=wins>=losses-max(1,math.ceil(.06*duel["matches"])) and territory_delta>=-.035
        benchmark_ok=game_objective(current)>=game_objective(incumbent)-.08
        quality_ok=q_bench>=-.05 and q_duel>=-.05
        development_improved=q_duel>=.04 and q_bench>=.02
        accepted=competitive and benchmark_ok and quality_ok and ((wins_ok and territory_delta>=-.015) or development_improved)
        extra=dict(candidate_quality=current["model_mean_quality"],champion_quality=incumbent["model_mean_quality"],
                   candidate_farm_density=current.get("model_mean_farm_density"),champion_farm_density=incumbent.get("model_mean_farm_density"),
                   candidate_fortified_border=current.get("model_mean_fortified_border"),champion_fortified_border=incumbent.get("model_mean_fortified_border"),
                   candidate_economy=current.get("model_mean_economy"),champion_economy=incumbent.get("model_mean_economy"),
                   candidate_farms_built=current.get("model_farms_built_per_100_rounds"),candidate_towers_built=current.get("model_towers_built_per_100_rounds"),
                   quality_delta=q_bench,competitive=competitive,development_improved=development_improved,quality_ok=quality_ok)
    return accepted, {**extra,
        "duel_wins": wins, "duel_losses": losses, "duel_ties": duel["ties"],
        "duel_candidate_territory": duel["model_mean_territory"],
        "duel_champion_territory": duel["baseline_mean_territory"],
        "candidate_vs_grandmaster": objective(current), "champion_vs_grandmaster": objective(incumbent),
        "gate": {"wins": wins_ok, "territory": territory_ok, "grandmaster": benchmark_ok},
    }


def finish_cycle(root, state, run):
    report = read_json(run / "neural-training-report.json")
    meta = read_json(run / "config.json")
    if report["seed_override"] != meta["seed"] or report["ppo_games"] != meta["games"]:
        raise ValueError("Report does not belong to this cycle")
    candidate = run / "neural-policy.bin"
    candidate_hash = model_hash(candidate)
    accepted, details = promotion(report)
    # Champion only changes after the direct duel and benchmark gate. All candidates remain archived.
    if model_hash(root / "champion.bin") != meta["champion_sha256"]:
        # A previous attempt may have completed the atomic promotion before the state update.
        if not (accepted and model_hash(root / "champion.bin") == candidate_hash):
            raise ValueError("Champion changed during this cycle; refuse to overwrite")
    if accepted:
        copy_model(candidate, root / "champion.bin")
        save_json(root / "champion-report.json", report)
        state["rejections"] = 0
    else:
        state["rejections"] += 1
    # Keep a training lineage even if promotion was declined, but periodically return to champion.
    if accepted or (state["rejections"] >= 3 and not (candidate.stat().st_size == MODEL_SIZE and (root/"champion.bin").stat().st_size != MODEL_SIZE)):
        copy_model(root / "champion.bin", root / "working-policy.bin")
        if state["rejections"] >= 3:
            state["rejections"] = 0
            details["restarted_from_champion"] = True
    else:
        copy_model(candidate, root / "working-policy.bin")
    state["completed_cycles"] += 1
    state["ppo_games"] += report["ppo_games"]
    state["ppo_samples"] += report["ppo_samples"]
    state["active"] = None
    state["champion_sha256"] = model_hash(root / "champion.bin")
    save_json(root / "state.json", state)
    record(root, dict(event="completed", run=run.name, promoted=accepted, candidate_sha256=candidate_hash,
                      champion_sha256=state["champion_sha256"], total_ppo_games=state["ppo_games"],
                      total_ppo_samples=state["ppo_samples"], profile=meta.get("profile"), training_events=report.get("training_events"), **details))
    print("Current champion:", root / "champion.bin", flush=True)


def recover(root, state):
    active = state.get("active")
    if not active:
        return
    if Path(active).name != active:
        raise ValueError("Unsafe run name")
    run = root / "runs" / active
    if (run / "neural-training-report.json").is_file() and (run / "neural-policy.bin").is_file():
        finish_cycle(root, state, run)
        return
    progress = run / "progress-policy.bin"
    recovered = False
    if progress.is_file():
        try:
            copy_model(progress, root / "working-policy.bin")
            recovered = True
        except ValueError as exc:
            print(f"Skipped damaged progress; saved working model retained: {exc}", file=sys.stderr)
    partial = {}
    if (run / "progress.json").is_file():
        try:
            partial = read_json(run / "progress.json")
        except (ValueError, OSError):
            pass
    if recovered:
        # Count only verified completed batches from interrupted runs.
        state["ppo_games"] += int(partial.get("ppo_games", 0))
        state["ppo_samples"] += int(partial.get("ppo_samples", 0))
    state["active"] = None
    save_json(root / "state.json", state)
    record(root, {"event": "recovered", "run": active, "restored_weights": recovered, "progress": partial})


def execute(cmd, env):
    proc = subprocess.Popen(cmd, cwd=REPO, env=env, start_new_session=True)
    try:
        return proc.wait()
    except KeyboardInterrupt:
        print("\nStopping after the last saved four-game batch...", flush=True)
        try:
            os.killpg(proc.pid, signal.SIGINT)
        except ProcessLookupError:
            pass
        try:
            proc.wait(timeout=20)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGTERM)
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                os.killpg(proc.pid, signal.SIGKILL)
                proc.wait()
        raise


def wait_browser_pause(root):
    """Also honor requests between Java cycles. No training process is killed."""
    request = root / ".play-pause"
    while True:
        try:
            token = request.read_text().strip()
            if time.time() - request.stat().st_mtime >= 15 or len(token) != 32 or any(ch not in "0123456789abcdef" for ch in token):
                return
        except OSError:
            return
        save_json(root / ".play-pause-ack.json", {"token": token, "run": None, "phase": "between"})
        time.sleep(.25)


def train(args):
    root = args.data_dir.expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    (root / "runs").mkdir(exist_ok=True)
    with (root / ".lock").open("w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit("Training is already running in this directory.")
        # A previous compiled browser runtime may be stale after a git pull.
        (root / ".play-runtime" / "protocol.txt").unlink(missing_ok=True)
        statefile = root / "state.json"
        if statefile.exists():
            state = read_json(statefile)
            model_hash(root / "champion.bin")
            model_hash(root / "working-policy.bin")
        else:
            if (root / "champion.bin").exists() or (root / "working-policy.bin").exists():
                raise SystemExit("Existing models without state. Use another --data-dir or restore state.json.")
            initial = args.seed_model or REPO / "assets/ai/neural-policy.bin"
            h = copy_model(initial, root / "champion.bin")
            copy_model(initial, root / "working-policy.bin")
            state = {"format": 1, "completed_cycles": 0, "ppo_games": 0, "ppo_samples": 0,
                     "rejections": 0, "active": None, "champion_sha256": h}
            save_json(statefile, state)
            record(root, {"event": "initialized", "champion_sha256": h})
        recover(root, state)
        settings=profiles.preset(args.profile) if args.profile else profiles.load(root)
        for key in ("games","rounds","validation","test","teacher_games","rules","diplomacy","fog","opponents"):
            value=getattr(args,key)
            if value is not None:settings[key]=value
        if args.large_maps:settings["maps"]=sorted(set(settings["maps"]+[9,16]))
        profiles.save(root,settings)
        for tool in (args.gradle, "java"):
            if not shutil.which(tool):
                raise SystemExit(f"Missing command: {tool}. Install JDK 17 and Gradle 8.7.")
        if not args.display and not shutil.which("xvfb-run"):
            raise SystemExit("Install xorg-server-xvfb, or use --display with a graphical session.")
        if not (REPO / "assets/splash.png").is_file():
            raise SystemExit("Full Antiyoy repository is required.")
        print(f"Training directory: {root}\nChampion: {root/'champion.bin'}\nCtrl+C stops safely. Cycles: {'unlimited' if args.cycles == 0 else args.cycles}", flush=True)
        completed = 0
        while args.cycles == 0 or completed < args.cycles:
            wait_browser_pause(root)
            settings=profiles.load(root)
            name = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + secrets.token_hex(4)
            run = root / "runs" / name
            run.mkdir()
            seed = secrets.randbelow(98_999_999) + 1
            copy_model(root / "working-policy.bin", run / "start-policy.bin")
            copy_model(root / "champion.bin", run / "reference-policy.bin")
            save_json(run / "config.json", {"games": settings["games"], "seed": seed,
                "champion_sha256": model_hash(run / "reference-policy.bin"), "start_sha256": model_hash(run / "start-policy.bin"),
                "rounds": settings["rounds"], "validation_games": settings["validation"], "test_games": settings["test"],
                "large_maps": any(x>=9 for x in settings["maps"]), "profile": settings})
            state["active"] = name
            save_json(statefile, state)
            env = os.environ.copy()
            env.update(RESUME_MODEL=str(run / "start-policy.bin"), REFERENCE_MODEL=str(run / "reference-policy.bin"),
                       TEACHER_GAMES=str(settings["teacher_games"]), NEURAL_TRAIN_PROFILE=json.dumps(settings), PPO_GAMES=str(settings["games"]), TRAIN_SEED=str(seed),
                       VALIDATION_GAMES=str(settings["validation"]), TEST_GAMES=str(settings["test"]), MAX_MINUTES=str(args.max_minutes),
                       ROUND_LIMIT=str(settings["rounds"]), LARGE_MAPS="1" if any(x>=9 for x in settings["maps"]) else "0",
                       JAVA_HEAP=args.heap, GRADLE_BIN=args.gradle, ALSOFT_DRIVERS="null",
                       NEURAL_WATCH_FILE=str(root / ".monitor-heartbeat"),
                       NEURAL_PAUSE_REQUEST=str(root / ".play-pause"), NEURAL_PAUSE_ACK=str(root / ".play-pause-ack.json"),
                       NEURAL_PLAY_RUNTIME=str(root / ".play-runtime"))
            if not args.display:
                env.setdefault("LIBGL_ALWAYS_SOFTWARE", "1")
            cmd = ["bash", str(HERE / "train-neural.sh"), str(REPO), str(run)]
            if not args.display:
                cmd = ["xvfb-run", "-a"] + cmd
            if args.nice:
                cmd = ["nice", "-n", str(args.nice)] + cmd
            print(f"\n=== {name} | {settings['games']} new games | {settings['name']} / {settings['rules']} | seed {seed} ===", flush=True)
            result = execute(cmd, env)
            if result != 0:
                print(f"Training stopped with status {result}; restart to recover progress from {run}", file=sys.stderr)
                return result
            finish_cycle(root, state, run)
            completed += 1
            if args.pause > 0:
                time.sleep(args.pause)
        return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=Path.home()/".local/share/antiyoy-training")
    parser.add_argument("--cycles", type=int, default=0, help="0 = unlimited")
    parser.add_argument("--games", type=int, default=None, help="PPO matches per cycle (multiple of 4)")
    parser.add_argument("--rounds", type=int, default=None, help="max national rounds per match")
    parser.add_argument("--validation", type=int, default=None, help="validation matches per checkpoint (even)")
    parser.add_argument("--test", type=int, default=None, help="new heldout and direct duel matches per series (even)")
    parser.add_argument("--profile",choices=profiles.WEIGHTS,help="apply a training preset; unspecified options persist between runs")
    parser.add_argument("--teacher-games",type=int,help="PPO warm-up games against Grandmaster in each cycle, multiple of 4")
    parser.add_argument("--rules",choices=("classic","extended","mixed"))
    parser.add_argument("--diplomacy",action=argparse.BooleanOptionalAction,default=None)
    parser.add_argument("--fog",action=argparse.BooleanOptionalAction,default=None)
    parser.add_argument("--opponents",choices=("mixed","self-play","grandmaster"))
    parser.add_argument("--large-maps", action="store_true", help="include occasional HUGE/GRAND training maps")
    parser.add_argument("--heap", default="3g", help="Java heap, e.g. 3g or 6g")
    parser.add_argument("--nice", type=int, default=10, help="CPU niceness 0–19")
    parser.add_argument("--max-minutes", type=int, default=0, help="max minutes per cycle; 0=unlimited")
    parser.add_argument("--pause", type=int, default=0, help="seconds between cycles")
    parser.add_argument("--display", action="store_true", help="use existing display rather than Xvfb")
    parser.add_argument("--gradle", default="gradle", help="Gradle executable")
    parser.add_argument("--seed-model", type=Path, help="initial model (only for a new training directory)")
    parser.add_argument("--check-model", type=Path, help="validate AYN2/AYN3/AYN4 weights and print SHA-256")
    args = parser.parse_args()
    if args.check_model:
        print(model_hash(args.check_model))
        return 0
    if args.cycles < 0 or not 0 <= args.nice <= 19 or not 0 <= args.max_minutes <= 1440 or args.pause < 0:
        parser.error("invalid training options")
    try:
        return train(args)
    except ValueError as exc:
        parser.error(str(exc))
    except KeyboardInterrupt:
        print("\nTraining stopped. Existing checkpoint and run history retained.", flush=True)
        return 130


if __name__ == "__main__":
    def interrupt(_signum, _frame):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM, interrupt)
    sys.exit(main())
