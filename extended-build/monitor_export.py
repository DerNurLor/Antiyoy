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
                    "apikey", "secret", "credentials", "privatekey"}
            or key.endswith(("token", "password", "apikey", "secret", "cookie")))


def write_report(output, root, snapshot, play=None):
    """Write a single valid JSON document; history is streamed record by record.

    This captures available data at export time, not an atomic training checkpoint.
    No model binaries, optimizer tensors, process logs or raw browser demonstrations are read. Only final human-match metadata is included.
    """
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

    def run_records():
        for directory in directories(root / "runs"):
            report = {"run": directory.name, **files(directory, RUN_FILES)}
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
    if play is not None:
        snapshot["play"] = {k: play[k] for k in PLAY_FIELDS if k in play}
    output.write(b'{"format":"antiyoy-training-export","version":1,"exported_at":')
    output.write(encode(started))
    output.write(b',"status":')
    output.write(encode(snapshot))
    output.write(b',"metadata":')
    output.write(encode(files(root, ROOT_FILES)))
    output.write(b',"history":')
    array(history_records())
    output.write(b',"runs":')
    array(run_records())
    output.write(b',"benchmarks":')
    array(suite_records("benchmarks"))
    output.write(b',"leagues":')
    array(suite_records("leagues"))
    output.write(b',"human_matches":')
    array(encode(d) for _,d in human_replay.manifests(root))
    output.write(b',"diagnostics":')
    diagnostics = dict(counts, warnings=warnings, finished_at=now(),
                       record_limit_bytes=RECORD_LIMIT, live_snapshot=True)
    output.write(encode(diagnostics))
    output.write(b"}\n")
    return diagnostics
