#!/usr/bin/env bash
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(cd "${1:?path to Antiyoy}" && pwd)"
dest="$(realpath -m "${2:-$here/dist/neural}")"
mkdir -p "$dest"
resume=()
if [[ -n "${RESUME_MODEL:-}" ]]; then resume+=("-PresumeModel=$(realpath "$RESUME_MODEL")"); fi
gradle --no-daemon --project-dir "$here/desktop-build" "-PantiyoyRoot=$repo" "-PneuralOutput=$dest" "-PteacherGames=${TEACHER_GAMES:-48}" "-PppoGames=${PPO_GAMES:-192}" "${resume[@]}" trainNeural 2>&1 | tee "$dest/neural-training.log"
grep -q 'NEURAL TRAIN PASS' "$dest/neural-training.log"
test -s "$dest/neural-policy.bin"
test -s "$dest/neural-training-report.json"
sha256sum "$dest/neural-policy.bin" > "$dest/neural-sha256.txt"
