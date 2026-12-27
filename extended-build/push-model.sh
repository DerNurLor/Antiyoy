#!/usr/bin/env bash
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
model="${1:-$HOME/.local/share/antiyoy-training/champion.bin}"
hash="$(python3 "$here/train-forever.py" --check-model "$model")"
pkg=yio.tro.antiyoy.extended.living
adb get-state >/dev/null
# Require the new model-import build (versionCode >= 10).
version="$(adb shell dumpsys package "$pkg" | sed -n 's/.*versionCode=\([0-9][0-9]*\).*/\1/p' | head -1 | tr -d '\r')"
if [[ ! "$version" =~ ^[0-9]+$ ]] || [[ "$version" -lt 10 ]]; then
    echo "Install Antiyoy Extended 0.7.0 or newer first." >&2; exit 2
fi
# Use binary-safe shell v2 without a terminal, and wait for its exit status.
adb shell "run-as $pkg mkdir -p files/ai"
adb shell -T "run-as $pkg sh -c 'cat > files/ai/neural-policy.bin.tmp'" < "$model"
remote="$(adb shell "run-as $pkg sha256sum files/ai/neural-policy.bin.tmp" | awk '{print $1}' | tr -d '\r')"
[[ "$remote" == "$hash" ]] || { echo "Model verification failed; previous weights retained" >&2; exit 1; }
adb shell "run-as $pkg mv files/ai/neural-policy.bin.tmp files/ai/neural-policy.bin"
adb shell am force-stop "$pkg"
adb shell am start -n "$pkg/yio.tro.antiyoy.extended.AndroidLauncher"
echo "Imported verified model: $hash"
