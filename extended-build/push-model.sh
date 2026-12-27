#!/usr/bin/env bash
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
model="${1:-$HOME/.local/share/antiyoy-training/champion.bin}"
hash="$(python3 "$here/train-forever.py" --check-model "$model")"
pkg=yio.tro.antiyoy.extended.living
adb get-state >/dev/null
# Require the new model-import build (versionCode >= 9).
version="$(adb shell dumpsys package "$pkg" | sed -n 's/.*versionCode=\([0-9][0-9]*\).*/\1/p' | head -1 | tr -d '\r')"
if [[ ! "$version" =~ ^[0-9]+$ ]] || [[ "$version" -lt 9 ]]; then
    echo "Install Antiyoy Extended 0.6.1 or newer first." >&2; exit 2
fi
adb exec-in "run-as $pkg sh -c 'mkdir -p files/ai && cat > files/ai/neural-policy.bin.tmp && mv files/ai/neural-policy.bin.tmp files/ai/neural-policy.bin'" < "$model"
remote="$(adb shell "run-as $pkg sha256sum files/ai/neural-policy.bin" | awk '{print $1}' | tr -d '\r')"
[[ "$remote" == "$hash" ]] || { echo "Model verification failed" >&2; exit 1; }
adb shell am force-stop "$pkg"
adb shell am start -n "$pkg/yio.tro.antiyoy.extended.AndroidLauncher"
echo "Imported verified model: $hash"
