"""Bounded, content-addressed cache of real classic-v1 benchmark matches.

Only stages 7/8/9 use the same fixed scenario population, Grandmaster seats
and greedy learner. In NeuralTrainingLauncher.createMatch, those stages
pin seed, map, seats, rules, fog, diplomacy, difficulty and round limit.
Reward weights influence learning trajectories only; Metrics.rawJson uses
unweighted event counts and diagnostic states. Stages 2-6 and 10 always
run fresh. This stores raw additive metrics, not promotion decisions.
"""
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import tempfile

import benchmark

SCHEMA = 1
MAX_SERIES = 32
MAX_FILE_BYTES = 4 * 1024 * 1024
HEX = re.compile(r"[0-9a-f]{64}")
FIXED_STAGES = (7, 8, 9)
DECISIONS = ("decisions", "spatial_decisions", "executed_actions", "invalid_actions",
             "neural_end_turns", "safety_stops")
COUNTS = ("matches", "wins", "baselineWins", "ties", "modelSeats", "baselineSeats",
          "modelSurvivors", "baselineSurvivors", "actualWins", "actualGames", "rounds",
          "modelFarms", "baseFarms", "modelTowers", "baseTowers", "modelRounds",
          "baseRounds", "decisions")
SCALARS = ("modelShare", "baselineShare", "modelProfit", "baseProfit", "modelQuality",
           "baseQuality", "modelPlacement", "basePlacement")
ARRAYS = {"modelStats": 4, "baseStats": 4, "modelSurvivorStats": 6, "baseSurvivorStats": 6}
EVENTS = ("modelEvents", "baselineEvents")


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def checksum(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def file_hash(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def tree_hash(path, ignored=()):
    path = Path(path)
    if not path.exists():
        return {"missing": True}
    if not path.is_dir():
        return {"file": file_hash(path)}
    files = []
    def traversal_error(exc):
        raise exc
    for directory, dirs, names in os.walk(path,onerror=traversal_error):
        dirs[:] = sorted(d for d in dirs if d not in ignored)
        if any((Path(directory)/d).is_symlink() for d in dirs):
            raise ValueError("Cannot fingerprint symbolic asset/classpath directory")
        for name in sorted(names):
            p = Path(directory) / name
            if p.is_file():
                files.append([str(p.relative_to(path)), file_hash(p)])
    return {"tree": files}


def runtime_fingerprint(classpath, java, assets, here, device, args):
    """Fingerprint actual compiled code, dependencies, assets and inference environment.

    Changes to any of these invalidate earlier matches. Paths and mtimes do
    not affect identity. The cache is a fixed-suite measurement, not a claim
    that float arithmetic is bitwise identical under all batch schedules.
    """
    import torch

    sources = [Path(here) / name for name in
               ("fixed_evaluation.py", "parallel-trainer.py", "torch_policy.py", "batched_inference.py")]
    jdk = subprocess.run([java, "-version"], check=True, stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, timeout=10).stdout.decode(errors="replace")
    runtime = dict(java=jdk, machine=platform.machine(), kernel=platform.release(),
                   python=sys.version, torch=str(torch.__version__), cuda=torch.version.cuda,
                   device=device, inference=args.inference,
                   tf32=bool(args.tf32 and device == "cuda"),
                   matmul_precision=torch.get_float32_matmul_precision(),torch_build=torch.__config__.show())
    if device == "cuda" and args.inference == "batched":
        props = torch.cuda.get_device_properties(torch.cuda.current_device())
        runtime["gpu"] = [props.name, props.major, props.minor, props.total_memory]
        # Include the installed driver where available. If absent, do not
        # guess an equivalent CUDA environment.
        runtime["driver"] = subprocess.run(
            ["nvidia-smi", "--query-gpu=driver_version", "--format=csv,noheader"],
            check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=10
        ).stdout.decode().strip()
    runtime["threads"] = torch.get_num_threads()
    runtime["cpu"] = platform.processor()
    try:
        lines = Path("/proc/cpuinfo").read_text().splitlines()
        runtime["cpu_features"] = sorted(set(line for line in lines if line.startswith(("model name", "flags", "Features"))))
    except OSError:
        pass
    return checksum(dict(schema=SCHEMA, runtime=runtime,
                         classpath=[tree_hash(p) for p in classpath.split(os.pathsep)],
                         java_binary=file_hash(java), assets=tree_hash(assets, (".lwjgl",)),
                         code=[file_hash(p) for p in sources]))


def eligible(stage, count, suite):
    if stage not in FIXED_STAGES or not benchmark.valid_id(suite):
        return False
    try:
        games, rounds = map(int, re.fullmatch(r"classic-v1-p([0-9]+)-r([0-9]+)", suite).groups())
        return benchmark.suite_id(games, rounds) == suite and count == games
    except (ValueError, AttributeError):
        return False


def scenario(index):
    k = index // 2
    return (1, 2, 4)[k % 3], (2, 4, 6)[(k // 3 + k) % 3]


def nonnegative(x):
    return type(x) is int and x >= 0


def finite(x):
    return type(x) in (int, float) and math.isfinite(x)


def checked_row(row, index, suite):
    """Reject malformed or inconsistent cache data before it can enter a gate."""
    if type(row) is not dict or type(index) is not int or index < 0:
        raise ValueError("Invalid cached match")
    games, rounds = map(int, re.fullmatch(r"classic-v1-p([0-9]+)-r([0-9]+)", suite).groups())
    size, factions = scenario(index)
    if index >= games or row.get("index") != index or row.get("map_size") != size or row.get("factions") != factions:
        raise ValueError("Cached scenario mismatch")
    if any(not nonnegative(row.get(k)) for k in DECISIONS) or row["invalid_actions"] != 0:
        raise ValueError("Invalid cached decision counts")
    m = row.get("metrics")
    if type(m) is not dict or set(m) != set(COUNTS + SCALARS + tuple(ARRAYS) + EVENTS):
        raise ValueError("Invalid cached metrics schema")
    if any(not nonnegative(m[k]) for k in COUNTS) or any(not finite(m[k]) for k in SCALARS):
        raise ValueError("Invalid cached metrics")
    if (m["matches"] != 1 or m["wins"] + m["baselineWins"] + m["ties"] != 1
        or m["modelSeats"] != factions // 2 or m["baselineSeats"] != factions // 2
        or m["modelSurvivors"] > m["modelSeats"] or m["baselineSurvivors"] > m["baselineSeats"]
        or not 0 <= m["actualWins"] <= min(m["wins"], m["actualGames"]) <= 1
        or m["actualGames"] > 1 or m["rounds"] > rounds
        or m["decisions"] != row["decisions"]):
        raise ValueError("Invalid cached match counts")
    for k, n in ARRAYS.items():
        if type(m[k]) is not list or len(m[k]) != n or any(not finite(v) for v in m[k]):
            raise ValueError("Invalid cached metric array")
    for k in EVENTS:
        if type(m[k]) is not dict or any(type(a) is not str or not nonnegative(v) for a, v in m[k].items()):
            raise ValueError("Invalid cached event counts")
    return {k: row[k] for k in ("index", "map_size", "factions", "metrics") + DECISIONS}


class Series:
    def __init__(self, cache, identity):
        self.cache = cache
        self.identity = identity
        self.path = cache.directory / (checksum(identity) + ".json")
        self.rows = {}
        try:
            if self.path.is_symlink() or self.path.stat().st_size > MAX_FILE_BYTES:
                raise ValueError("Unsafe/oversized cache entry")
            envelope = json.loads(self.path.read_text())
            data = envelope["data"]
            if envelope["sha256"] != checksum(data) or data["identity"] != identity:
                raise ValueError("Cache checksum or identity mismatch")
            if type(data["rows"]) is not dict:
                raise ValueError("Invalid cached rows")
            for key, item in data["rows"].items():
                index = int(key)
                if str(index) != key or type(item["run"]) is not str:
                    raise ValueError("Invalid cache row identity")
                self.rows[index] = dict(row=checked_row(item["row"], index, identity["suite"]), run=item["run"])
            os.utime(self.path, None)
        except FileNotFoundError:
            pass
        except (OSError, ValueError, KeyError, TypeError, OverflowError) as exc:
            self.rows = {}
            cache.warn("Ignored invalid fixed evaluation cache: " + str(exc))

    def store(self, row, run):
        """One finished real match, durable even if the remaining series stops."""
        try:
            index = row["index"]
            normalized = checked_row(row, index, self.identity["suite"])
            self.rows[index] = dict(row=normalized, run=run)
            data = dict(identity=self.identity, rows={str(k): v for k, v in self.rows.items()})
            payload = canonical(dict(data=data, sha256=checksum(data))) + b"\n"
            if len(payload) > MAX_FILE_BYTES:
                raise ValueError("Fixed cache entry size limit")
            self.cache.write(self.path, payload)
        except (OSError, ValueError, KeyError, TypeError, OverflowError) as exc:
            # Cache is optional. The freshly verified worker result remains
            # authoritative and proceeds through normal evaluation.
            self.cache.warn("Cannot save fixed evaluation cache: " + str(exc))


class Cache:
    def __init__(self, root, fingerprint):
        self.directory = Path(root) / "fixed-evaluation-cache-v1"
        if self.directory.is_symlink():
            raise ValueError("Unsafe fixed cache directory")
        self.directory.mkdir(mode=0o700, exist_ok=True)
        self.fingerprint = fingerprint
        self.warned = False
        self.prune()

    def warn(self, message):
        if not self.warned:
            print(message, file=sys.stderr, flush=True)
            self.warned = True

    def series(self, stage, count, suite, actor):
        if not eligible(stage, count, suite) or HEX.fullmatch(actor) is None:
            return None
        return Series(self, dict(schema=SCHEMA, runtime=self.fingerprint, suite=suite, actor=actor))

    def write(self, path, payload):
        # Write/replacement and fsync happen before the row can be reused.
        existed = path.exists()
        fd, tmp = tempfile.mkstemp(prefix=".match-", suffix=".tmp", dir=self.directory)
        try:
            with os.fdopen(fd, "wb") as file:
                file.write(payload)
                file.flush()
                os.fsync(file.fileno())
            os.replace(tmp, path)
            # If a process stops mid-series, all fully committed matches survive.
            dirfd = os.open(self.directory, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(dirfd)
            finally:
                os.close(dirfd)
        finally:
            Path(tmp).unlink(missing_ok=True)
        if not existed:
            self.prune()

    def prune(self):
        try:
            files = sorted((p for p in self.directory.iterdir()
                            if p.is_file() and not p.is_symlink() and p.suffix == ".json" and HEX.fullmatch(p.stem)),
                           key=lambda p: p.stat().st_mtime_ns, reverse=True)
            for p in files[MAX_SERIES:]:
                p.unlink(missing_ok=True)
            # Only the single locked trainer writes this cache. Leftover private
            # temp files from a previous interruption cannot become entries.
            for p in self.directory.glob(".match-*.tmp"):
                if not p.is_symlink():
                    p.unlink(missing_ok=True)
        except OSError as exc:
            self.warn("Cannot prune fixed evaluation cache: " + str(exc))
