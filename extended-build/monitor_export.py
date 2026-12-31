"""Portable, read-only diagnostic reports from the local training data directory."""
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import re
import training_storage
import human_replay

RECORD_LIMIT = 32 * 1024 * 1024
RUN_FILES = ("config.json", "progress.json", "parallel.json", "neural-training-report.json",
             "selection.json", "storage-compacted.json", "ppo-metrics.json", "validation.json", "evaluations.json", "evaluation-current.json", "evaluation-batches.json", "human-learning.json")
ROOT_FILES = ("initial-model.json", "champion-report.json", "torch-optimizer.json",
              "training-profile.json", "storage-settings.json", "storage-status.json", "resource-control.json")
PLAY_FIELDS = ("requested", "paused", "launching", "playing", "frame", "game",
               "model", "model_sha256", "model_source", "model_verified", "error")


def now():
    return datetime.now(timezone.utc).isoformat()


def reject_constant(value):
    raise ValueError("Non-finite JSON: " + value)


def finite_float(value):
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("Non-finite JSON number")
    return number


def redact(value, paths):
    if isinstance(value, dict):
        return {key: redact(item, paths) for key, item in value.items()
                if not sensitive(key)}
    if isinstance(value, list):
        return [redact(item, paths) for item in value]
    if isinstance(value, str):
        for path, replacement in paths:
            value = value.replace(path, replacement)
    return value


def sensitive(key):
    key = re.sub(r"[^a-z0-9]", "", key.lower())
    return (key in {"token", "session", "sessionid", "cookie", "authorization", "password",
                    "apikey", "secret", "credentials", "privatekey", "chatid", "botid"}
            or key.endswith(("token", "password", "apikey", "secret", "cookie")))



# Compact exports retain diagnostic summaries, not repeated copies of every
# evaluation. The original archive is untouched and available via full mode.
RECENT_CYCLES=64
RECENT_RECOVERIES=16
RECENT_RUNS=2
TREND_BUCKETS=48
HISTORY_KEYS=("event","run","time","promoted","candidate_sha256","champion_sha256","total_ppo_games","total_ppo_samples",
    "profile","training_events","benchmark_id","fixed_pass","fixed_candidate","fixed_reference","fixed_gate","fixed_floors",
    "candidate_vs_grandmaster","champion_vs_grandmaster","candidate_quality","champion_quality","candidate_economy","champion_economy",
    "candidate_fortified_border","champion_fortified_border","candidate_farm_density","champion_farm_density","candidate_farms_built","candidate_towers_built",
    "duel_wins","duel_losses","duel_ties","duel_candidate_territory","duel_champion_territory","league_branch","league_improved","league_rollback",
    "evolution","league_head_sha256","league_transfer","candidate_passed","competitive","quality_ok","development_improved","experiment","performance",
    "backend","model_width","minibatch","rollout_games","parallel_workers","training_curriculum","evaluation_plan","restored_weights","progress")
TREND_KEYS=("candidate_vs_grandmaster","champion_vs_grandmaster","candidate_quality","champion_quality","candidate_farm_density",
            "candidate_fortified_border","candidate_economy","duel_candidate_territory")
METRIC_KEYS=("map_size","factions","matches","wins_by_territory","opponent_wins","ties","actual_wins","actual_finishes",
             "model_seats","baseline_seats","model_survivors","baseline_survivors","rounds","decisions","model_events","baseline_events",
             "model_mean_territory","model_mean_quality","model_mean_profit","model_mean_farm_density","model_mean_fortified_border",
             "model_mean_economy","model_mean_army_ready","model_mean_placement","model_survivor_mean_quality","model_survivor_mean_profit",
             "model_survivor_mean_farm_density","model_survivor_mean_fortified_border","model_survivor_mean_economy","model_survivor_mean_army_ready",
             "model_farms_built_per_100_rounds","model_towers_built_per_100_rounds","baseline_mean_territory","baseline_mean_quality",
             "baseline_mean_profit","baseline_mean_farm_density","baseline_mean_fortified_border","baseline_mean_economy","baseline_mean_army_ready",
             "baseline_mean_placement","baseline_farms_built_per_100_rounds","baseline_towers_built_per_100_rounds",
             "baseline_survivor_mean_quality","baseline_survivor_mean_profit","baseline_survivor_mean_farm_density","baseline_survivor_mean_fortified_border",
             "baseline_survivor_mean_economy","baseline_survivor_mean_army_ready")
SCENARIO_KEYS=("map_size","factions","matches","wins_by_territory","opponent_wins","ties","actual_wins","actual_finishes",
               "model_seats","baseline_seats","model_survivors","baseline_survivors","model_mean_territory","model_mean_quality",
               "model_mean_farm_density","model_mean_fortified_border","model_mean_placement","model_mean_economy","model_mean_army_ready",
               "baseline_mean_territory","baseline_mean_quality","baseline_mean_fortified_border")
def select(d,keys):
    return {k:d[k] for k in keys if k in d} if isinstance(d,dict) else {}

def metric(d,scenarios=True):
    if not isinstance(d,dict):return d
    out=select(d,METRIC_KEYS)
    if scenarios and isinstance(d.get("scenarios"),list):
        out["scenarios"]=[select(x,SCENARIO_KEYS) for x in d["scenarios"][:128]]
    return out

def evaluation_row(d,scenarios=True):
    out=select(d,("stage","ppo_games","sha256","target","collected","complete","group","id","matches","actor_sha256","reused","source_runs"))
    if "metrics" in d:out["metrics"]=metric(d["metrics"],scenarios)
    if scenarios and isinstance(d.get("scenarios"),list):
        out["scenarios"]=[select(x,SCENARIO_KEYS) for x in d["scenarios"][:128]]
    return out

def report_summary(d,detail=True):
    if not isinstance(d,dict):return d
    keys=("format","model_format","model_width","parameters","inputs","backend","parallel_workers","peak_parallel_workers",
          "optimizer_restored","training_events","profile_name","rules","diplomacy","fog","seed","teacher_games","ppo_games","teacher_turns",
          "ppo_turns","teacher_samples","ppo_samples","all_decisions","spatial_decisions","executed_actions","invalid_actions","neural_end_turns",
          "safety_stops","selected_after_ppo_games","selected_distance_from_imitation","benchmark_id","evaluation_plan","seed_override","round_limit",
          "large_maps","inference","resource_control","worker_restarts","training_scenarios","training_opponents","training_curriculum","training_matchups","prefetch_used",
          "prefetch_replayed","optimized_samples","resource_mode","tf32","performance","minibatch","epochs","rollout_games","rollout_packets","league_shortlist",
          "evolution","league_matches","league_rollout_opponents","league_war_opponent","human_learning","human_replay_schedule","search_learning")
    out=select(d,keys)
    for k in ("heldout_trained","heldout_reference","heldout_random","head_to_head","fixed_candidate","fixed_reference"):
        if k in d:out[k]=metric(d[k],detail)
    # Older reports used heldout_imitation for the reference; not both copies.
    if "heldout_reference" not in d and "heldout_imitation" in d:out["heldout_reference"]=metric(d["heldout_imitation"],detail)
    if detail and isinstance(d.get("validation"),list):out["validation"]=[evaluation_row(x,False) for x in d["validation"][-32:] if isinstance(x,dict)]
    if detail and isinstance(d.get("fixed_archive"),list):
        out["fixed_archive"]=[dict(select(x,("sha256","path")),metrics=metric(x.get("metrics"),False)) for x in d["fixed_archive"][-12:] if isinstance(x,dict)]
    return out

class HistoryTrend:
    """Bounded chronological bins, retaining counts and min/mean/max on older cycles."""
    def __init__(self):self.buckets=[]
    def add(self,r):
        b=dict(cycles=1,promoted=int(r.get("promoted") is True),first_game=r.get("total_ppo_games"),last_game=r.get("total_ppo_games"),metrics={})
        for k in TREND_KEYS:
            x=r.get(k)
            if type(x) in (int,float) and math.isfinite(x):b["metrics"][k]=dict(n=1,mean=x,min=x,max=x)
        self.buckets.append(b)
        if len(self.buckets)>TREND_BUCKETS:
            # Merge the smallest adjacent pair (oldest on ties); balanced bins
            # preserve the chronology without unbounded growth or rereads.
            i=min(range(len(self.buckets)-1),key=lambda j:self.buckets[j]["cycles"]+self.buckets[j+1]["cycles"])
            a,b=self.buckets[i:i+2];a["cycles"]+=b["cycles"];a["promoted"]+=b["promoted"];a["last_game"]=b["last_game"]
            for k,v in b["metrics"].items():
                m=a["metrics"].get(k)
                if m is None:a["metrics"][k]=v
                else:
                    n=m["n"]+v["n"];m["mean"]=(m["mean"]*m["n"]+v["mean"]*v["n"])/n;m["n"]=n
                    m["min"]=min(m["min"],v["min"]);m["max"]=max(m["max"],v["max"])
            self.buckets[i:i+2]=[a]


def write_report(output, root, snapshot, play=None, mode="full"):
    """Write a single valid JSON document; history is streamed record by record.

    This captures available data at export time, not an atomic training checkpoint.
    No model binaries, optimizer tensors, process logs or raw browser demonstrations are read. Only final human-match metadata is included.
    """
    if mode not in ("compact","full"):raise ValueError("Invalid export mode")
    compact=mode=="compact"
    root = Path(root).resolve()
    started = now()
    project = Path(__file__).resolve().parents[1]
    paths = sorted({str(root): "$TRAINING_DIR", str(project): "$PROJECT",
                    str(Path.home()): "$HOME"}.items(), key=lambda p: -len(p[0]))
    warnings = []
    counts = dict(history_entries=0, invalid_history_lines=0, run_count=0, warning_count=0)

    def warn(path, reason):
        counts["warning_count"] += 1
        if len(warnings) < 100:
            warnings.append({"file": str(path.relative_to(root)), "reason": reason})

    def encode(value):
        return json.dumps(redact(value, paths), ensure_ascii=False, allow_nan=False,
                          separators=(",", ":")).encode("utf-8")

    def read(path):
        try:
            path = training_storage.safe(root, path)
            if not training_storage.regular(path):
                return None
            with path.open("rb") as f:
                data = f.read(RECORD_LIMIT + 1)
            if len(data) > RECORD_LIMIT:
                warn(path, "JSON file exceeds per-record limit")
                return None
            value = json.loads(data, parse_constant=reject_constant, parse_float=finite_float)
            if not isinstance(value, dict):
                raise ValueError("Expected object")
            return value
        except (OSError, ValueError, RecursionError):
            warn(path, "Unreadable or invalid JSON")
            return None

    def files(directory, names):
        result = {}
        for name in names:
            value = read(directory / name)
            if value is not None:
                result[name] = value
        return result

    def directories(directory):
        try:
            directory = training_storage.safe(root, directory)
            return sorted(p for p in directory.iterdir() if not p.is_symlink() and p.is_dir())
        except FileNotFoundError:
            return []
        except (OSError, ValueError):
            warn(directory, "Unreadable directory")
            return []

    def history_records():
        path = root / "history.jsonl"
        try:
            path = training_storage.safe(root, path)
            if not training_storage.regular(path):
                return
            with path.open("rb") as f:
                end = f.seek(0, 2)
                f.seek(0)
                while f.tell() < end:
                    line = f.readline(min(RECORD_LIMIT + 1, end - f.tell()))
                    if not line:
                        break
                    if len(line) > RECORD_LIMIT:
                        while not line.endswith(b"\n") and f.tell() < end:
                            line = f.readline(min(65536, end - f.tell()))
                            if not line:
                                break
                        counts["invalid_history_lines"] += 1
                        continue
                    if not line.strip():
                        continue
                    try:
                        value = json.loads(line, parse_constant=reject_constant, parse_float=finite_float)
                        if not isinstance(value, dict):
                            raise ValueError("Expected object")
                        # Serialise before starting a new element in the output.
                        encoded = encode(value)
                    except (ValueError, RecursionError):
                        counts["invalid_history_lines"] += 1
                        continue
                    counts["history_entries"] += 1
                    yield encoded
        except (OSError, ValueError):
            warn(path, "Unreadable history")

    def array(records):
        first = True
        output.write(b"[")
        for record in records:
            if not first:
                output.write(b",")
            output.write(record)
            first = False
        output.write(b"]")


    def compact_run(directory):
        report={"run":directory.name}
        raw=files(directory,("config.json","progress.json","selection.json","neural-training-report.json","ppo-metrics.json",
                             "validation.json","evaluations.json","evaluation-current.json","evaluation-batches.json","human-learning.json"))
        for k in ("config.json","progress.json","selection.json"):
            if k in raw:report[k]=raw[k]
        if "neural-training-report.json" in raw:
            report["neural-training-report.json"]=report_summary(raw["neural-training-report.json"])
            if "validation.json" in raw:report["neural-training-report.json"].pop("validation",None)
        for k in ("ppo-metrics.json","human-learning.json"):
            if k in raw:
                rows=raw[k].get("rows",[])
                report[k]={"rows":rows[-128:],"total_rows":len(rows)}
        if "validation.json" in raw:
            rows=raw["validation.json"].get("rows",[])
            report["validation.json"]={"rows":[evaluation_row(r,False) for r in rows[-32:] if isinstance(r,dict)],"total_rows":len(rows)}
        # A finished report already contains the result series. Keep a limited
        # active evaluation view only when the final report has not appeared.
        if "neural-training-report.json" not in raw:
            if "evaluations.json" in raw:
                rows=raw["evaluations.json"].get("rows",[])
                report["evaluations.json"]={"rows":[evaluation_row(r) for r in rows[-12:] if isinstance(r,dict)],"total_rows":len(rows)}
            if "evaluation-current.json" in raw:report["evaluation-current.json"]=evaluation_row(raw["evaluation-current.json"])
            if "evaluation-batches.json" in raw:
                groups=raw["evaluation-batches.json"].get("groups",[])
                report["evaluation-batches.json"]={"groups":[evaluation_row(r,False) for r in groups[-16:] if isinstance(r,dict)],"total_groups":len(groups)}
        return report

    all_runs=directories(root/"runs")
    selected_runs=all_runs
    if compact:
        # Keep active/viewed run and newest finished run if available.
        viewed=snapshot.get("viewed_run")
        active=snapshot.get("active_run")
        preferred=[p for p in all_runs if p.name in (active,viewed)]
        last_finished=next((p for p in reversed(all_runs) if (p/"neural-training-report.json").is_file()),None)
        if last_finished and last_finished not in preferred:preferred.append(last_finished)
        for p in reversed(all_runs):
            if len(preferred)>=RECENT_RUNS:break
            if p not in preferred:preferred.append(p)
        selected_runs=sorted(preferred[:RECENT_RUNS])
    def run_records():
        for directory in selected_runs:
            report = compact_run(directory) if compact else {"run": directory.name, **files(directory, RUN_FILES)}
            try:
                encoded = encode(report)
            except (ValueError, RecursionError):
                warn(directory, "Invalid run report")
                continue
            counts["run_count"] += 1
            yield encoded

    def suite_records(name):
        for suite in directories(root / name):
            index = read(suite / "index.json")
            if index is not None:
                yield encode({"suite": suite.name, "index": index})

    snapshot = {k: v for k, v in snapshot.items() if k not in ("history", "history_revision", "play")}
    if compact:
        snapshot.pop("diagnostics_runs",None);snapshot.pop("presets",None)
        if isinstance(snapshot.get("live"),dict):
            snapshot["live"]={k:v for k,v in snapshot["live"].items() if k not in ("cells","intelligence")}
        if isinstance(snapshot.get("league"),dict):
            # Rating list can grow with the number of archived models.
            l=dict(snapshot["league"]);ratings=l.get("ratings")
            if isinstance(ratings,dict) and len(ratings)>64:
                ranked=sorted(ratings.items(),key=lambda kv:kv[1].get("elo",0) if isinstance(kv[1],dict) else 0,reverse=True)
                l["ratings_total"]=len(ratings);l["ratings"]=dict(ranked[:64])
            snapshot["league"]=l
    if play is not None:
        snapshot["play"] = {k: play[k] for k in PLAY_FIELDS if k in play}
    output.write(b'{"format":"antiyoy-training-export","version":'+(b"2" if compact else b"1")+b',"exported_at":')
    output.write(encode(started))
    if compact:output.write(b',"mode":"compact"')
    output.write(b',"status":')
    output.write(encode(snapshot))
    meta=files(root,ROOT_FILES)
    if compact and "champion-report.json" in meta:
        meta["champion-report.json"]=report_summary(meta["champion-report.json"],False)
    output.write(b',"metadata":')
    output.write(encode(meta))
    output.write(b',"history":')
    trend=HistoryTrend()
    if compact:
        from collections import deque
        completed=deque();other=deque(maxlen=RECENT_RECOVERIES)
        overview=dict(completed=0,promoted=0,other=0)
        for i,raw in enumerate(history_records()):
            d=select(json.loads(raw),HISTORY_KEYS)
            if d.get("event")=="completed":
                overview["completed"]+=1;overview["promoted"]+=int(d.get("promoted") is True)
                completed.append((i,d))
                if len(completed)>RECENT_CYCLES:trend.add(completed.popleft()[1])
            else:overview["other"]+=1;other.append((i,d))
        array(encode(d) for _,d in sorted([*completed,*other],key=lambda item:item[0]))
        overview["completed_included"]=len(completed);overview["other_included"]=len(other)
        output.write(b',"history_overview":');output.write(encode(overview))
        output.write(b',"history_trend":');output.write(encode(trend.buckets))
    else:array(history_records())
    output.write(b',"runs":')
    array(run_records())
    if not compact:
        output.write(b',"benchmarks":')
        array(suite_records("benchmarks"))
        output.write(b',"leagues":')
        array(suite_records("leagues"))
    human=human_replay.manifests(root)
    output.write(b',"human_matches":')
    array(encode(d) for _,d in (human[:32] if compact else human))
    output.write(b',"diagnostics":')
    diagnostics = dict(counts, warnings=warnings, finished_at=now(),
                       record_limit_bytes=RECORD_LIMIT, live_snapshot=True)
    if compact:
        diagnostics.update(mode="compact",total_run_count=len(all_runs),total_human_matches=len(human),
                           full_archive_available=True,omitted="Older run files, duplicate evaluations, map cells, detailed per-scenario events and old human matches remain in the full archive.")
    output.write(encode(diagnostics))
    output.write(b"}\n")
    return diagnostics
