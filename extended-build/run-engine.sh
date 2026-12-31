#!/usr/bin/env bash
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ "$#" -lt 1 ]; then echo "Usage: ./run-engine.sh /path/to/Antiyoy [league|world|graphics|normal|doctrine|easy|neural-world|mobile-mcts]" >&2; exit 2; fi
repo="$(cd "$1" && pwd)"
mode="${2:-league}"
case "$mode" in league|world|graphics|normal|doctrine|easy|neural-world|mobile-mcts) ;; *) exit 2;; esac
mkdir -p "$here/dist"
# Don't overwrite a previous tournament or modify its saved data.
if [ "$mode" = league ] && [ -e "$repo/assets/antiyoy-league-v031.csv" ]; then
    echo "Move existing league CSV aside before starting a new league." >&2; exit 2
fi
gradle --no-daemon --project-dir "$here/desktop-build" "-PantiyoyRoot=$repo" run --args="$mode" | tee "$here/dist/$mode-engine.log"
if [ "$mode" != normal ]; then
    grep -q "ENGINE PASS: $mode" "$here/dist/$mode-engine.log"
fi
if [ "$mode" = league ]; then
    cp "$repo/assets/antiyoy-league-v031.csv" "$here/dist/"
    python3 "$here/league-report.py" "$here/dist/antiyoy-league-v031.csv" --require-complete | tee "$here/dist/league-report.txt"
fi

if [ "$mode" = graphics ]; then
    cp "$repo/assets/antiyoy-render-overview.png" "$repo/assets/antiyoy-render-close.png" "$here/dist/"
fi
