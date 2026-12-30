#!/usr/bin/env bash
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(cd "${1:?Usage: ./build-android.sh /path/to/patched/Antiyoy}" && pwd)"
sdk="${ANDROID_HOME:-${ANDROID_SDK_ROOT:-}}"
if [ ! -d "$repo/assets" ] || [ ! -f "$repo/assets/splash.png" ]; then
    echo "Full original repository required (source and assets)." >&2; exit 2
fi
if ! command -v gradle >/dev/null; then
    echo "Gradle 8.7 and JDK 17 required." >&2; exit 2
fi
if [ ! -f "$sdk/platforms/android-34/android.jar" ] || [ ! -x "$sdk/build-tools/34.0.0/apksigner" ]; then
    echo "Set ANDROID_HOME to SDK with platform 34 and build-tools 34.0.0." >&2; exit 2
fi
export ANDROID_HOME="$sdk"
mkdir -p "$here/dist"
# Remove only the previous output of this script, not user source files.
rm -f "$here/dist/Antiyoy-Extended-v0.9.0-debug.apk"
gradle --no-daemon --project-dir "$here/android-build" "-PantiyoyRoot=$repo" assembleDebug
apk="$here/android-build/build/outputs/apk/debug/android-build-debug.apk"
if [ ! -f "$apk" ]; then
    mapfile -t apks < <(find "$here/android-build/build/outputs/apk/debug" -maxdepth 1 -name '*.apk' -type f)
    [ "${#apks[@]}" -eq 1 ] || { echo "Expected a single APK" >&2; exit 1; }
    apk="${apks[0]}"
fi
"$sdk/build-tools/34.0.0/apksigner" verify --verbose "$apk"
"$sdk/build-tools/34.0.0/aapt" dump badging "$apk" | tee "$here/dist/apk-badging.txt"
grep -q "name='yio.tro.antiyoy.extended.living'" "$here/dist/apk-badging.txt"
cp "$apk" "$here/dist/Antiyoy-Extended-v0.9.0-debug.apk"
sha256sum "$here/dist/Antiyoy-Extended-v0.9.0-debug.apk" | tee "$here/dist/apk-sha256.txt"
