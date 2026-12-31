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
import benchmark
import neural_league as league
import autonomous_league as evolution
import model_format as formats
import resource_plan as resources
import training_storage as storage
import checkpoint_commit
import human_replay

HERE = Path(__file__).resolve().parent
REPO = HERE.parent
LEGACY_SIZE=formats.LEGACY_SIZE
MODEL_INPUTS=formats.INPUTS
PREVIOUS_SIZE=formats.PREVIOUS_SIZE
MODEL_SIZE=formats.MODEL_SIZE

def model_hash(path):
    try:return formats.details(path)["sha256"]
    except ValueError as exc:
        if str(exc).startswith(("Invalid AYN","Truncated")):raise ValueError(f"Incorrect AYN2/AYN3/AYN4/AYN5 model format: {path}") from exc
        raise

def compatible_width(path):
    return formats.details(path)["width"]


def atomic_write(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True,exist_ok=True)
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


def promotion(report,autonomous=False):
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
    if autonomous:
        a=evolution.metrics(current,current["matches"]);b=evolution.metrics(incumbent,incumbent["matches"])
        benchmark_ok=evolution.strength(a)>=evolution.strength(b)-.05 and a["game"]>=b["game"]-.08 and a["actual_win_rate"]>=b["actual_win_rate"]-.05
        accepted=wins_ok and territory_ok and benchmark_ok
        for k in ("quality_ok","competitive","development_improved"):extra.pop(k,None)
        extra.update(autonomous_strength=evolution.strength(a),autonomous_reference_strength=evolution.strength(b))
    return accepted, {**extra,
        "duel_wins": wins, "duel_losses": losses, "duel_ties": duel["ties"],
        "duel_candidate_territory": duel["model_mean_territory"],
        "duel_champion_territory": duel["baseline_mean_territory"],
        "candidate_vs_grandmaster": objective(current), "champion_vs_grandmaster": objective(incumbent),
        "gate": {"wins": wins_ok, "territory": territory_ok, "grandmaster": benchmark_ok},
    }


def benchmark_dir(root,suite):
    if not benchmark.valid_id(suite):raise ValueError("Invalid benchmark directory")
    return root/"benchmarks"/suite

def benchmark_index(root,suite):
    path=benchmark_dir(root,suite)/"index.json"
    return read_json(path) if path.is_file() else None

def archive_candidates(root,suite,champion_sha):
    # Bootstrap the first stable suite with up to three prior AYN4 champions.
    # Previous scores only nominate candidates; actual ranking uses the new fixed test.
    if benchmark_index(root,suite) is not None:return []
    from collections import deque
    try:
        with (root/"history.jsonl").open(encoding="utf-8") as f:lines=deque(f,maxlen=500)
    except FileNotFoundError:return []
    rows=[]
    for line in lines:
        try:
            row=json.loads(line)
            if row.get("event")=="completed" and row.get("promoted") is True:rows.append(row)
        except (ValueError,AttributeError):continue
    def number(row,key):
        x=row.get(key);return x if isinstance(x,(int,float)) and math.isfinite(x) else -1e9
    # Pick quality leader, game leader, most recent distinct model in round-robin order.
    lists=[sorted(rows,key=lambda h:number(h,"candidate_quality"),reverse=True),sorted(rows,key=lambda h:number(h,"candidate_vs_grandmaster"),reverse=True),list(reversed(rows))]
    picked=[];seen={champion_sha}
    for group in lists:
        for row in group:
            run=row.get("run")
            if not isinstance(run,str) or Path(run).name!=run or run in (".",".."):continue
            f=root/"runs"/run/"neural-policy.bin"
            try:
                if formats.details(f)["format"] not in (4,5):continue
                sha=model_hash(f)
            except (OSError,ValueError):continue
            if sha in seen or sha!=row.get("candidate_sha256"):continue
            seen.add(sha);picked.append({"sha256":sha,"path":str(f.relative_to(root))});break
    return picked

def archive_file(root,suite,path,sha):
    store=benchmark_dir(root,suite)/"models"
    store.mkdir(parents=True,exist_ok=True)
    if model_hash(path)!=sha:raise ValueError("Archived model checksum changed")
    dest=store/(sha+".bin")
    if dest.exists():
        if model_hash(dest)!=sha:raise ValueError("Corrupt benchmark archive")
    elif storage.snapshot(root,path,dest,expected=sha)[0]!=sha:raise ValueError("Wrong benchmark archive")

def preserve_optimizer(root, run):
    """Adam checkpoint follows exactly the selected/working AYN4 hash, not the latest attempt."""
    active=root/"working-policy.bin"
    sha=model_hash(active)
    for model_name,opt_name in (("neural-policy.bin","selected-optimizer.pt"),("progress-policy.bin","progress-optimizer.pt")):
        model=run/model_name;opt=run/opt_name
        if model.is_file() and opt.is_file() and model_hash(model)==sha:
            atomic_write(root/"torch-optimizer.pt",opt.read_bytes())
            save_json(root/"torch-optimizer.json",{"model_sha256":sha})
            return
    # Rollback / Java training: an optimizer for unrelated weights must never be attached.
    marker=root/"torch-optimizer.json"
    try:
        if read_json(marker).get("model_sha256")==sha:return
    except (OSError,ValueError):pass
    (root/"torch-optimizer.pt").unlink(missing_ok=True)
    marker.unlink(missing_ok=True)


def finish_cycle(root, state, run):
    report = read_json(run / "neural-training-report.json")
    meta = read_json(run / "config.json")
    if report["seed_override"] != meta["seed"] or report["ppo_games"] != meta["games"]:
        raise ValueError("Report does not belong to this cycle")
    candidate = run / "neural-policy.bin"
    candidate_hash = model_hash(candidate)
    current_champion=model_hash(root/"champion.bin")
    reference_hash=meta["champion_sha256"]
    suite=meta.get("benchmark_id")
    experiment=bool(meta.get("experiment"))
    journal=run/"selection.json"
    if journal.exists():
        choice=read_json(journal)
        if choice["candidate_sha256"]!=candidate_hash or choice["reference_sha256"]!=reference_hash:raise ValueError("Selection journal mismatch")
        accepted,details,index=choice["accepted"],choice["details"],choice["index"]
    else:
        autonomous=evolution.enabled(meta.get("league"))
        fresh_ok,details=promotion(report,autonomous)
        index=None
        if suite:
            archives=meta.get("benchmark_archive",[])
            passed,index,fixed=(evolution.evaluate if autonomous else benchmark.evaluate)(report,benchmark_index(root,suite),suite,candidate_hash,reference_hash,run.name,fresh_ok,experiment,[a["sha256"] for a in archives])
            details.update(fixed);accepted=passed and not experiment
        else:
            # Completed old runs remain usable for learning, but cannot bypass a fixed benchmark.
            accepted=current_champion==candidate_hash and fresh_ok and current_champion!=reference_hash
            details.update(legacy_unverified=True,experiment=experiment)
        if experiment:details["experiment_focus"]=meta.get("experiment_focus")
        save_json(journal,dict(candidate_sha256=candidate_hash,reference_sha256=reference_hash,accepted=accepted,details=details,index=index))
    if current_champion!=reference_hash and not (accepted and current_champion==candidate_hash):
        raise ValueError("Champion changed during this cycle; refuse to overwrite")
    if suite:
        archive_file(root,suite,candidate,candidate_hash)
        archive_file(root,suite,run/"reference-policy.bin",reference_hash)
        for a in meta.get("benchmark_archive",[]):
            path=root/a["path"]
            if not path.resolve().is_relative_to((root/"runs").resolve()):raise ValueError("Unsafe historical archive path")
            archive_file(root,suite,path,a["sha256"])
        save_json(benchmark_dir(root,suite)/"index.json",index)
        if state.get("benchmark_id")!=suite:state["degradation_streak"]=0
        state["benchmark_id"]=suite
    if meta.get("league"):
        for item in report["league_shortlist"]:
            path=run/"checkpoints"/("at-%d.bin"%item["ppo_games"])
            archive_file(root,suite,path,item["sha256"])
        for opponent in meta["league"]["pool"]:
            archive_file(root,suite,root/opponent["path"],opponent["sha256"])
        d,result=league.finish(root,meta,report,details,run,model_hash)
        save_json(league.path(root,suite),d)
        details.update(result)
        if accepted:
            copy_model(candidate,root/"champion.bin")
            copy_model(candidate,root/"working-policy.bin")
            save_json(root/"champion-report.json",report)
            state["rejections"]=state["degradation_streak"]=0
            preserve_optimizer(root,run)
    elif not experiment:
        if accepted:
            copy_model(candidate,root/"champion.bin")
            save_json(root/"champion-report.json",report)
            state["rejections"]=0
        else:state["rejections"]+=1
        if suite:
            state["degradation_streak"]=0 if details["fixed_pass"] else state.get("degradation_streak",0)+1
        rollback=state["rejections"]>=3 or state.get("degradation_streak",0)>=2
        if accepted:
            copy_model(root/"champion.bin",root/"working-policy.bin")
        elif rollback:
            source=root/"champion.bin"
            if index and index["records"].get("overall"):
                sha=index["records"]["overall"]["sha256"]
                source=benchmark_dir(root,suite)/"models"/(sha+".bin")
                if model_hash(source)!=sha:raise ValueError("Rollback archive damaged")
            if candidate.stat().st_size==MODEL_SIZE and source.stat().st_size!=MODEL_SIZE:
                copy_model(candidate,root/"working-policy.bin")
            else:
                details["rollback_sha256"]=copy_model(source,root/"working-policy.bin")
                details["restarted_from_champion"]=True
                state["rejections"]=0;state["degradation_streak"]=0
        else:copy_model(candidate,root/"working-policy.bin")
        preserve_optimizer(root,run)
    details["backend"]=report.get("backend","java")
    for key in ("training_curriculum","training_matchups","evaluation_plan"):
        if key in report:details[key]=report[key]
    if "parallel_workers" in report:details["parallel_workers"]=report["parallel_workers"]
    if report.get("performance"):
        details["performance"]=report["performance"]
        details["model_width"]=report.get("model_width")
        details["minibatch"]=report.get("minibatch")
        details["rollout_games"]=report.get("rollout_games")
    # Experiments never write champion.bin or working-policy.bin, even when they pass all gates.
    state["completed_cycles"] += 1
    state["ppo_games"] += report["ppo_games"]
    state["ppo_samples"] += report["ppo_samples"]
    human_replay.commit_schedule(state,meta,report)
    state["active"] = None
    state["champion_sha256"] = model_hash(root / "champion.bin")
    save_json(root / "state.json", state)
    record(root, dict(event="completed",run=run.name,promoted=accepted,candidate_sha256=candidate_hash,
                      champion_sha256=state["champion_sha256"],total_ppo_games=state["ppo_games"],
                      total_ppo_samples=state["ppo_samples"],profile=meta.get("profile"),training_events=report.get("training_events"),**details))
    print("Current champion:",root/"champion.bin",flush=True)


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
    directory,partial=checkpoint_commit.locate(run)
    if directory is not None:
        try:
            checkpoint_commit.restore_aliases(run,directory)
            config=read_json(run/"config.json") if (run/"config.json").is_file() else {}
            if config.get("league"):
                suite=config["benchmark_id"];d=league.load(root,suite)
                b=league.branch_state(d,config["league"])
                snapshot=read_json(run/"progress.json")
                e=league.entry(root,progress,model_hash,optimizer=run/"progress-optimizer.pt")
                if e["sha256"]!=snapshot.get("model_sha256"):raise ValueError("Incomplete league checkpoint")
                if not b.get("best") and config["league"]["seed"].get("metrics") and (not evolution.enabled(config["league"]) or "actual_win_rate" in config["league"]["seed"]["metrics"]):b["best"]=config["league"]["seed"]
                b["head"]=e
                if config["league"].get("transfer") and b.get("last_transfer_sha256")!=config["league"]["transfer"]["to_sha256"]:
                    b["last_transfer_sha256"]=config["league"]["transfer"]["to_sha256"]
                    b["transfers"]=b.get("transfers",0)+1
                save_json(league.path(root,suite),d)
            elif config.get("experiment"):model_hash(progress)
            else:
                copy_model(progress, root / "working-policy.bin")
                preserve_optimizer(root,run)
            recovered = True
        except (ValueError,OSError) as exc:
            print(f"Skipped damaged progress; saved working model retained: {exc}", file=sys.stderr)
    partial = partial or {}
    if recovered:
        # Count only verified completed batches from interrupted runs.
        state["ppo_games"] += int(partial.get("ppo_games", 0))
        state["ppo_samples"] += int(partial.get("ppo_samples", 0))
        if partial.get("checkpoint_schema")==1:human_replay.commit_schedule(state,config,partial)
    state["active"] = None
    save_json(root / "state.json", state)
    record(root, {"event": "recovered", "run": active, "restored_weights": recovered, "progress": partial})


def execute(cmd, env, lock_fd=None):
    wrapped=[sys.executable,str(HERE/"process_guard.py"),str(os.getpid()),*cmd]
    proc = subprocess.Popen(wrapped, cwd=REPO, env=env, start_new_session=True, pass_fds=() if lock_fd is None else (lock_fd,))
    try:
        return proc.wait()
    except KeyboardInterrupt:
        print("\nStopping; retaining the last committed PPO packet and evaluation results...", flush=True)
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


def manage_storage(root,state,config):
    try:
        result=storage.compact(root,state,config)
    except (OSError,ValueError,TypeError,KeyError) as exc:
        # Never guess about references when an index is missing or malformed.
        info=storage.allocated(root);limit=int(config['limit_gib']*storage.GIB)
        result=dict(**info,limit_bytes=limit,keep_recent=config['keep_recent'],reclaimed_bytes=0,removed_files=0,linked_files=0,
            over_limit=bool(limit and info['allocated_bytes']>=limit),warnings=[str(exc)],timestamp_ms=int(time.time()*1000))
        storage.atomic_json(root/'storage-status.json',result)
    print('STORAGE',json.dumps(result,ensure_ascii=False),flush=True)
    if result['over_limit']:
        print('Storage limit reached; protected checkpoints preserved. Increase --storage-limit-gib or move the training directory.',flush=True)
    return result


def standalone_storage(args):
    root=args.data_dir.expanduser().resolve()
    if not root.is_dir():raise ValueError('Training directory does not exist')
    config=storage.settings(root,args.storage_limit_gib,args.storage_keep_recent)
    if args.storage_report:
        info=storage.allocated(root);limit=int(config['limit_gib']*storage.GIB)
        print(json.dumps(dict(**info,limit_bytes=limit,keep_recent=config['keep_recent'],over_limit=bool(limit and info['allocated_bytes']>=limit)),ensure_ascii=False,indent=2));return 0
    with (root/'.lock').open('a') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise ValueError('Stop training before standalone cleanup.')
        state=read_json(root/'state.json')
        storage.atomic_json(root/'storage-settings.json',config)
        manage_storage(root,state,config)
    return 0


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
            initial=args.seed_model or REPO/"assets/ai/neural-policy.bin"
            if args.grow_from_model:
                from torch_policy import grow_checkpoint
                width=formats.ARCHITECTURES[args.architecture]
                source=args.grow_from_model.expanduser()
                initial=root/"initial-policy.bin"
                random_seed=args.model_seed if args.model_seed is not None else secrets.randbits(32)
                source_info=formats.details(source)
                grow_checkpoint(source,initial,width,random_seed)
                save_json(root/"initial-model.json",dict(seed=random_seed,grown_from=source_info,**formats.details(initial)))
                print("Expanded existing policy into wider architecture:",initial,flush=True)
            elif args.fresh_model or (args.architecture not in ("auto","ayn4") and not args.seed_model):
                from torch_policy import random_checkpoint
                width=formats.ARCHITECTURES["deep" if args.architecture=="auto" else args.architecture]
                initial=root/"initial-policy.bin"
                random_seed=args.model_seed if args.model_seed is not None else secrets.randbits(32)
                random_checkpoint(initial,width,random_seed)
                save_json(root/"initial-model.json",dict(seed=random_seed,**formats.details(initial)))
                print("Fresh random checkpoint:",initial,flush=True)
            desired=formats.ARCHITECTURES.get(args.architecture)
            if desired and compatible_width(initial)!=desired:raise ValueError("Seed checkpoint architecture mismatch")
            if args.backend=="java" and formats.details(initial)["format"]==5:raise ValueError("AYN5 requires a PyTorch backend")
            h = copy_model(initial, root / "champion.bin")
            copy_model(initial, root / "working-policy.bin")
            state = {"format": 1, "completed_cycles": 0, "ppo_games": 0, "ppo_samples": 0,
                     "rejections": 0, "active": None, "champion_sha256": h}
            save_json(statefile, state)
            record(root, {"event": "initialized", "champion_sha256": h})
        # Do not silently downgrade an existing deep run or overwrite its weights.
        recover(root, state)
        storage_config=storage.settings(root,args.storage_limit_gib,args.storage_keep_recent)
        storage.atomic_json(root/"storage-settings.json",storage_config)
        if manage_storage(root,state,storage_config)["over_limit"]:return 0
        active_model=formats.details(root/"working-policy.bin")
        champion_model=formats.details(root/"champion.bin")
        desired=formats.ARCHITECTURES.get(args.architecture)
        if desired and (active_model["width"]!=desired or champion_model["width"]!=desired):
            raise ValueError("Existing directory has another architecture. Use a new --data-dir.")
        if args.backend=="java" and (active_model["format"]==5 or champion_model["format"]==5):
            raise ValueError("AYN5 requires --backend cuda, cpu or auto")
        if (args.fresh_model or args.grow_from_model) and statefile.exists() and state["completed_cycles"]:
            print("Existing run resumed; --fresh-model never resets saved data.",flush=True)
        rivals=[]
        for rival in args.league_rival:
            sha=model_hash(rival.expanduser());target=root/"rivals"/(sha+".bin")
            if not target.is_file():storage.snapshot(root,rival.expanduser().resolve(),target,expected=sha)
            elif model_hash(target)!=sha:raise ValueError("Stored rival checksum mismatch")
            rivals.append(dict(path=str(target.relative_to(root)),sha256=sha))
        # Persist external rivals as immutable snapshots so restarting without the
        # original file path still compares against the same historical networks.
        for target in sorted((root/"rivals").glob("*.bin")):
            sha=model_hash(target)
            if target.stem!=sha:raise ValueError("Stored rival filename/checksum mismatch")
            if all(e["sha256"]!=sha for e in rivals):rivals.append(dict(path=str(target.relative_to(root)),sha256=sha))
        settings=profiles.preset(args.profile) if args.profile else profiles.load(root)
        for key in ("games","rounds","validation","test","teacher_games","rules","diplomacy","fog","opponents","auto_experiments","search_distill"):
            value=getattr(args,key)
            if value is not None:settings[key]=value
        if args.large_maps:settings["maps"]=sorted(set(settings["maps"]+[9,16]))
        if settings["opponents"]=="autonomous" and args.backend=="java":raise ValueError("Autonomous evolution requires --backend cuda, cpu or auto")
        if settings["search_distill"] and args.backend=="java":raise ValueError("MCTS distillation requires --backend cuda, cpu or auto")
        profiles.save(root,settings)
        for tool in (args.gradle, "java"):
            if not shutil.which(tool):
                raise SystemExit(f"Missing command: {tool}. Install JDK 17 and Gradle 8.7.")
        if not args.display and not shutil.which("xvfb-run"):
            raise SystemExit("Install xorg-server-xvfb, or use --display with a graphical session.")
        if not (REPO / "assets/splash.png").is_file():
            raise SystemExit("Full Antiyoy repository is required.")
        # Save only validated runtime options for safe subsequent panel/bot resume.
        from trainer_control import record_launch
        try:record_launch(root,args)
        except (OSError,ValueError) as exc:print("Could not save monitor launch options:",exc,flush=True)
        print(f"Training directory: {root}\nChampion: {root/'champion.bin'}\nCtrl+C stops safely. Cycles: {'unlimited' if args.cycles == 0 else args.cycles}", flush=True)
        completed = 0
        while args.cycles == 0 or completed < args.cycles:
            wait_browser_pause(root)
            settings=profiles.load(root)
            base_profile=settings
            suite=benchmark.suite_id(args.benchmark_games,args.benchmark_rounds)
            autonomous=settings["opponents"]=="autonomous"
            if (autonomous or settings["search_distill"]) and args.backend=="java":raise ValueError("Autonomous evolution and MCTS distillation require a PyTorch backend")
            use_league=args.league or autonomous
            experiment=not use_league and settings["auto_experiments"] and (state["completed_cycles"]+1)%4==0
            focus=None
            if experiment:
                settings,focus=benchmark.experiment_profile(settings,benchmark_index(root,suite),state["completed_cycles"]+1)
                settings=profiles.validate(settings)
            archives=archive_candidates(root,suite,model_hash(root/"champion.bin"))
            name = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ") + "-" + secrets.token_hex(4)
            run = root / "runs" / name
            run.mkdir()
            seed = secrets.randbelow(98_999_999) + 1
            league_config=None
            if use_league:
                settings,league_config=league.plan(root,suite,settings,benchmark_index(root,suite),model_hash,args.shortlist,args.league_games,rivals)
                settings=profiles.validate(settings)
                origin=league.verified(root,league_config["seed"],model_hash)
                if origin is None:raise ValueError("Invalid league seed")
                if compatible_width(origin)!=active_model["width"]:raise ValueError("League training branch architecture mismatch")
                storage.snapshot(root,origin,run/"start-policy.bin",expected=league_config["seed"]["sha256"])
                opt=league_config["seed"].get("optimizer")
                if opt:
                    optpath=(root/opt).resolve()
                    if optpath.is_relative_to(root) and optpath.is_file():atomic_write(run/"start-optimizer.pt",optpath.read_bytes())
                # Persist the exact immutable donor, not a mutable champion.bin alias.
                league_config["seed"]["path"]=str((run/"start-policy.bin").relative_to(root))
                league_config["seed"].pop("optimizer",None)
                if (run/"start-optimizer.pt").is_file():league_config["seed"]["optimizer"]=str((run/"start-optimizer.pt").relative_to(root))
                if league_config.get("transfer"):
                    print("LEAGUE TRANSFER",json.dumps(league_config["transfer"]),flush=True)
                for i,e in enumerate(league_config["pool"]):
                    dest=run/("league-opponent-%d.bin"%i)
                    storage.snapshot(root,root/e["path"],dest,expected=e["sha256"])
                    e["path"]=str(dest.relative_to(root))
                print("LEAGUE",league_config["branch"],"focus",league_config["focus"],flush=True)
            else:
                storage.snapshot(root,root / ("champion.bin" if experiment else "working-policy.bin"),run / "start-policy.bin")
            storage.snapshot(root,root / "champion.bin",run / "reference-policy.bin")
            save_json(run / "config.json", {"games": settings["games"], "seed": seed,
                "champion_sha256": model_hash(run / "reference-policy.bin"), "start_sha256": model_hash(run / "start-policy.bin"),
                "rounds": settings["rounds"], "validation_games": settings["validation"], "test_games": settings["test"],
                "large_maps": any(x>=9 for x in settings["maps"]), "profile": settings,"base_profile":base_profile,
                "league":league_config,"benchmark_id":suite,"benchmark_archive":archives,"experiment":experiment,"experiment_focus":focus,
                "human_ppo_offset":state["ppo_games"],
                "human_replay_schedule":human_replay.schedule_for(state,dict(league=league_config,experiment=experiment,experiment_focus=focus)),
                "architecture":formats.details(run/"start-policy.bin"),"backend":args.backend,"workers":args.workers,"minibatch":args.minibatch,"epochs":args.epochs,"worker_heap":args.worker_heap,"worker_stall_seconds":args.worker_stall_seconds,"rollout_games":args.rollout_games,"async_rollout":args.async_rollout,"rollout_max_mib":args.rollout_max_mib,"resource_mode":args.resource_mode,"auto_worker_cap":args.auto_worker_cap,"ram_reserve_mib":args.ram_reserve_mib,"inference":args.inference,"inference_batch":args.inference_batch,"inference_wait_ms":args.inference_wait_ms,"fixed_cache":args.fixed_cache,"tf32":args.tf32})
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
                       NEURAL_PLAY_RUNTIME=str(root / ".play-runtime"), NEURAL_BENCHMARK_GAMES=str(args.benchmark_games),
                       NEURAL_BENCHMARK_ROUNDS=str(args.benchmark_rounds), NEURAL_BENCHMARK_ARCHIVE=json.dumps([dict(a,path=str(root/a["path"])) for a in archives]))
            if not args.display:
                env.setdefault("LIBGL_ALWAYS_SOFTWARE", "1")
            if args.backend=="java":
                cmd = ["bash", str(HERE / "train-neural.sh"), str(REPO), str(run)]
            else:
                cmd=[sys.executable,str(HERE/"parallel-trainer.py"),"--run",str(run),"--backend",args.backend,
                     "--workers",str(args.workers),"--worker-heap",args.worker_heap,"--worker-stall-seconds",str(args.worker_stall_seconds),"--inference",args.inference,"--rollout-games",str(args.rollout_games),
                     "--resource-mode",args.resource_mode,"--auto-worker-cap",str(args.auto_worker_cap),"--ram-reserve-mib",str(args.ram_reserve_mib),
                     "--rollout-max-mib",str(args.rollout_max_mib),"--inference-batch",str(args.inference_batch),"--inference-wait-ms",str(args.inference_wait_ms),
                     "--minibatch",str(args.minibatch),"--epochs",str(args.epochs),"--gradle",args.gradle,"--max-minutes",str(args.max_minutes)]
                if not args.async_rollout:cmd.append("--no-async-rollout")
                if not args.fixed_cache:cmd.append("--no-fixed-cache")
                if args.amp:cmd.append("--amp")
                if args.tf32:cmd.append("--tf32")
            if not args.display:
                cmd = ["xvfb-run", "-a"] + cmd
            if args.nice:
                cmd = ["nice", "-n", str(args.nice)] + cmd
            print(f"\n=== {name} | {settings['games']} new games | {settings['name']} / {settings['rules']} | seed {seed} ===", flush=True)
            result = execute(cmd, env, lock.fileno())
            if result != 0:
                print(f"Training stopped with status {result}; restart to recover progress from {run}", file=sys.stderr)
                return result
            finish_cycle(root, state, run)
            completed += 1
            if manage_storage(root,state,storage_config)["over_limit"]:return 0
            if args.pause > 0:
                time.sleep(args.pause)
        return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=Path.home()/".local/share/antiyoy-training")
    parser.add_argument("--cycles", type=int, default=0, help="0 = unlimited")
    parser.add_argument("--storage-limit-gib",type=float,help="stop safely between cycles at this allocated size; 0=unlimited; default 30, persisted")
    parser.add_argument("--storage-keep-recent",type=int,help="keep extra progress/Adam of this many recent runs; default 2, persisted")
    group=parser.add_mutually_exclusive_group()
    group.add_argument("--storage-cleanup",action="store_true",help="compact finalized runs without starting training (requires trainer stopped)")
    group.add_argument("--storage-report",action="store_true",help="print allocated storage without modifying it")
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
    parser.add_argument("--benchmark-games",type=int,default=48,help="fixed benchmark matches per actor (even; separate suite if changed)")
    parser.add_argument("--benchmark-rounds",type=int,default=120,help="fixed historical benchmark round limit")
    parser.add_argument("--search-distill",action=argparse.BooleanOptionalAction,default=None,help="learn from independently verified MCTS decisions")
    parser.add_argument("--auto-experiments",action=argparse.BooleanOptionalAction,default=None,help="isolated reward tuning every fourth cycle")
    parser.add_argument("--large-maps", action="store_true", help="include occasional HUGE/GRAND training maps")
    parser.add_argument("--backend",choices=("java","auto","cuda","cpu"),default="java",help="legacy Java or parallel PyTorch (auto selects CUDA if available)")
    parser.add_argument("--workers",type=int,default=0,help="parallel game JVMs; 0 = automatic CPU/RAM sizing")
    parser.add_argument("--worker-heap",default="768m",help="per-worker JVM heap, e.g. 768m")
    parser.add_argument("--worker-stall-seconds",type=int,default=300,help="retry a match after this many seconds without engine progress; 0 disables the timeout")
    parser.add_argument("--async-rollout",action=argparse.BooleanOptionalAction,default=True,help="bounded version-checked rollout lookahead (PyTorch)")
    parser.add_argument("--rollout-games",type=int,choices=resources.ROLLOUT_CHOICES,default=8,help="games per immutable PPO rollout packet")
    parser.add_argument("--rollout-max-mib",type=int,default=4096,help="soft maximum temporary rollout data, MiB")
    parser.add_argument("--resource-mode",choices=("balanced","intensive"),default="balanced",help="auto workers: physical-core estimate or logical cores")
    parser.add_argument("--auto-worker-cap",type=int,default=0,help="auto mode maximum, 0 selects 6 balanced / 12 intensive")
    parser.add_argument("--ram-reserve-mib",type=int,default=1536,help="reserve available RAM and throttle admissions under pressure")
    parser.add_argument("--minibatch",type=int,default=512,help="PyTorch PPO minibatch")
    parser.add_argument("--epochs",type=int,default=2,help="PPO passes per rollout")
    parser.add_argument("--league",action="store_true",help="independent adaptive PPO branches, shortlist and historical league")
    parser.add_argument("--shortlist",type=int,default=3,help="number of validation checkpoints for fixed evaluation")
    parser.add_argument("--league-games",type=int,default=8,help="paired league games per opponent")
    parser.add_argument("--inference",choices=("local","batched"),default="local",help="batched worker inference on PyTorch device (experimental)")
    parser.add_argument("--fixed-cache",action=argparse.BooleanOptionalAction,default=True,help="reuse verified fixed-suite matches (PyTorch only); --no-fixed-cache plays each one again")
    parser.add_argument("--inference-batch",type=int,default=0,help="maximum batched requests, 0=number of workers")
    parser.add_argument("--inference-wait-ms",type=float,default=.35,help="maximum time collecting extra inference requests")
    parser.add_argument("--tf32",action="store_true",help="opt-in fast FP32 matrix multiplication on Ampere or newer CUDA")
    parser.add_argument("--amp",action="store_true",help="opt-in CUDA FP16 mixed precision")
    parser.add_argument("--heap", default="3g", help="Java heap, e.g. 3g or 6g")
    parser.add_argument("--nice", type=int, default=10, help="CPU niceness 0–19")
    parser.add_argument("--max-minutes", type=int, default=0, help="max minutes per cycle; 0=unlimited")
    parser.add_argument("--pause", type=int, default=0, help="seconds between cycles")
    parser.add_argument("--display", action="store_true", help="use existing display rather than Xvfb")
    parser.add_argument("--gradle", default="gradle", help="Gradle executable")
    parser.add_argument("--architecture",choices=("auto",*formats.ARCHITECTURES),default="auto",help="AYN5 width selection (new data directory), auto retains existing architecture")
    parser.add_argument("--fresh-model",action="store_true",help="initialize random weights only for a new data directory; safe to resume")
    parser.add_argument("--grow-from-model",type=Path,help="initialize wider AYN5 from a narrower AYN5 in a NEW data directory")
    parser.add_argument("--model-seed",type=int,help="reproducible random initialization seed")
    parser.add_argument("--league-rival",type=Path,action="append",default=[],help="immutable external model opponent (may be AYN4 or AYN5)")
    parser.add_argument("--seed-model", type=Path, help="initial model (only for a new training directory)")
    parser.add_argument("--check-model", type=Path, help="validate AYN2/AYN3/AYN4/AYN5 weights and print SHA-256")
    args = parser.parse_args()
    if args.check_model:
        print(model_hash(args.check_model))
        return 0
    if args.storage_cleanup or args.storage_report:
        try:return standalone_storage(args)
        except (ValueError,OSError) as exc:parser.error(str(exc))
    import re
    match=re.fullmatch(r"(\d+)([mMgG])",args.worker_heap)
    worker_mib=int(match[1])*(1024 if match[2].lower()=="g" else 1) if match else 0
    if args.worker_stall_seconds!=0 and not 30<=args.worker_stall_seconds<=3600:parser.error("worker stall timeout must be 0 or 30–3600 seconds")
    if not 0<=args.workers<=16 or not 256<=worker_mib<=4096 or not 32<=args.minibatch<=16384 or not 1<=args.epochs<=10:
        parser.error("invalid parallel worker or optimizer settings")
    if not 0<=args.auto_worker_cap<=16 or not 512<=args.ram_reserve_mib<=16384 or not 128<=args.rollout_max_mib<=32768 or not 0<=args.inference_batch<=64 or not 0<=args.inference_wait_ms<=10:
        parser.error("invalid resource or batching settings")
    if args.grow_from_model and (args.fresh_model or args.seed_model or args.architecture in ("auto","ayn4") or args.backend=="java"):
        parser.error("--grow-from-model requires explicit wider AYN5 architecture and a PyTorch backend, without other initializers")
    if not 1<=args.shortlist<=4 or not 4<=args.league_games<=48 or args.league_games%2:
        parser.error("invalid league shortlist or game count")
    if args.league and args.backend=="java":parser.error("--league requires a PyTorch backend")
    if args.inference=="batched" and args.backend=="java":parser.error("batched inference requires PyTorch")
    if args.fresh_model and args.seed_model:parser.error("--fresh-model and --seed-model are mutually exclusive")
    if args.league_rival and not args.league:parser.error("--league-rival requires --league")
    if args.model_seed is not None and not 0<=args.model_seed<2**63:parser.error("invalid initialization seed")
    if args.backend=="java" and (args.fresh_model or args.architecture not in ("auto","ayn4")):parser.error("new architectures require a PyTorch backend")
    if args.backend!="java":
        import importlib.util
        if importlib.util.find_spec("torch") is None or importlib.util.find_spec("numpy") is None:
            parser.error("PyTorch and NumPy required; run in your training virtualenv.")
    try:benchmark.suite_id(args.benchmark_games,args.benchmark_rounds)
    except ValueError as exc:parser.error(str(exc))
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
