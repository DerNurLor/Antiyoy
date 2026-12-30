"""One-click JSON export, including the complete history and private-data exclusions."""
import fcntl
import gzip
import json
from pathlib import Path
import tempfile
import threading
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from test_monitor import monitor, write_json


def test_export():
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        run = root / "runs" / "active"
        worker = run / "workers" / "1"
        worker.mkdir(parents=True)
        old = root / "runs" / "old"
        old.mkdir()
        (root / "runs" / "symlink").symlink_to(old, target_is_directory=True)
        for suite in ("classic-v1-p48-r120", "classic-v1-p8-r12"):
            for kind in ("benchmarks", "leagues"):
                directory = root / kind / suite
                directory.mkdir(parents=True)
                write_json(directory / "index.json", {"suite": suite, "score": .23})
        write_json(root / "state.json", {"active": "active", "benchmark_id": "classic-v1-p48-r120",
                                          "secret": "PRIVATE-SECRET"})
        write_json(root / "initial-model.json", {"parameters": 5316373, "path": str(root / "champion.bin")})
        write_json(old / "config.json", {"games": 384})
        write_json(old / "neural-training-report.json", {"strength": .4, "nested": {"control_token": "PRIVATE-TOKEN"}})
        write_json(old / "selection.json", {"chosen": "abc"})
        write_json(old / "ppo-metrics.json", {"rows": [{"ppo_games": 64, "entropy": .8, "critic_mae": .15}]})
        write_json(old / "validation.json", {"rows": [{"ppo_games":64,"metrics":{"matches":8,"wins_by_territory":2}}]})
        write_json(old / "evaluation-current.json", {"stage":2,"ppo_games":128,"target":8,"collected":3,"complete":False,
                    "scenarios":[{"map_size":1,"factions":2,"matches":3,"wins_by_territory":1}]})
        (old / "progress.json").write_text('{"bad":NaN}')
        write_json(run / "config.json", {"backend": "cuda", "minibatch": 2048})
        write_json(run / "progress.json", {"ppo_games": 64, "ppo_samples": 12345})
        write_json(run / "parallel.json", {"workers": 2, "telemetry_version": 2,
                    "phase": "rollout", "timestamp_ms": int(time.time()*1000),
                    "worker_states": [{"id": 1, "job": {"stage": "ppo", "index": 0}}]})
        write_json(worker / "live.json", {"timestamp_ms": int(time.time()*1000),
                                         "stage": "ppo", "match_index": 1,
                                         "cells": [[1, 2, 0, 3, 0]]})
        (root / "champion.bin").write_bytes(b"PRIVATE-WEIGHTS")
        (old / "game.log").write_text("PRIVATE-LOG")
        rows = [{"event": "completed", "run": "old", "total_ppo_games": i} for i in range(150)]
        rows.append({"event": "recovered", "run": "active"})
        padding = "x" * 18000
        # Over 2 MiB, exercises spooled-to-disk transfer, not just small responses.
        for row in rows:
            row["test_padding"] = padding
        (root / "history.jsonl").write_text("".join(json.dumps(row)+"\n" for row in rows)
                                          + '{"truncated":\n{"bad":NaN}\n')
        with monitor.server(root, 0) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{server.server_port}"
            try:
                with urlopen(base + "/") as response:
                    assert b'id="exportReport"' in response.read()
                with urlopen(base + "/api/status") as response:
                    status = json.load(response)
                assert len(status["history"]) == 120
                token = status["play"]["control_token"]
                with (root / ".lock").open("w") as lock:
                    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    with urlopen(base + "/api/export?worker=1&mode=full-json", timeout=15) as response:
                        assert response.headers["Content-Disposition"].startswith('attachment; filename="antiyoy-report-')
                        assert response.headers["Cache-Control"] == "no-store"
                        assert response.headers["Content-Type"].startswith("application/json")
                        raw = response.read()
                        assert len(raw) == int(response.headers["Content-Length"])
                    assert not (worker / ".monitor-heartbeat").exists(), "Export must not activate observation"
                data = json.loads(raw)
                assert data["format"] == "antiyoy-training-export" and data["version"] == 1
                assert data["history"] == rows
                assert data["diagnostics"]["history_entries"] == 151
                assert data["diagnostics"]["invalid_history_lines"] == 2
                assert data["diagnostics"]["warning_count"] == 1
                assert data["status"]["selected_worker"] == 1
                assert data["status"]["live"]["cells"] == [[1, 2, 0, 3, 0]]
                assert "history" not in data["status"]
                assert data["metadata"]["initial-model.json"]["path"] == "$TRAINING_DIR/champion.bin"
                assert len(data["runs"]) == 2
                diag=next(r for r in data["status"]["diagnostics_runs"] if r["run"]=="old")
                assert diag["ppo"][0]["entropy"]==.8 and diag["validation"][0]["matches"]==8
                assert not diag["scenario_source"]["complete"] and diag["scenarios"][0]["matches"]==3
                assert data["runs"][1]["evaluation-current.json"]["collected"]==3
                assert data["runs"][1]["selection.json"]["chosen"] == "abc"
                assert len(data["benchmarks"]) == len(data["leagues"]) == 2
                for private in (token.encode(), str(root).encode(), b"PRIVATE-SECRET", b"PRIVATE-TOKEN",
                                b"PRIVATE-WEIGHTS", b"PRIVATE-LOG"):
                    assert private not in raw
                with urlopen(base+"/api/export?worker=1") as response:
                    compact_raw = response.read()
                compact = json.loads(compact_raw)
                assert compact["version"] == 2 and compact["mode"] == "compact"
                assert compact["history_overview"]["completed"] == 150
                assert len(compact["history"]) == 65
                assert sum(b["cycles"] for b in compact["history_trend"]) == 86
                assert len(compact["history_trend"]) <= 48
                assert compact["diagnostics"]["total_run_count"] == 2
                assert len(compact["runs"]) == 2
                assert "diagnostics_runs" not in compact["status"]
                assert b"test_padding" not in compact_raw and b"PRIVATE-TOKEN" not in compact_raw
                assert len(compact_raw) < 200000
                with urlopen(base+"/api/export?mode=full&worker=1") as response:
                    assert response.headers["Content-Type"] == "application/gzip"
                    assert response.headers["Content-Disposition"].endswith('.json.gz"')
                    restored = json.loads(gzip.decompress(response.read()))
                assert restored["history"] == rows
                assert restored["status"]["live"]["cells"] == [[1,2,0,3,0]]
                try:
                    urlopen(Request(base+"/api/export", headers={"Host": "attacker.example"}))
                except HTTPError as exc:
                    assert exc.code == 403
                else:
                    raise AssertionError("Export host check missing")
            finally:
                server.shutdown()
                thread.join()
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        with monitor.server(root, 0) as server:
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                with urlopen(f"http://127.0.0.1:{server.server_port}/api/export") as response:
                    data = json.load(response)
                assert data["history"] == data["runs"] == []
                assert data["diagnostics"]["warning_count"] == 0
            finally:
                server.shutdown()
                thread.join()
    print("MONITOR COMPACT / FULL / GZIP EXPORT PASS")


if __name__ == "__main__":
    test_export()
