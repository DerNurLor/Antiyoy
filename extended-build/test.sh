#!/usr/bin/env bash
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(cd "${1:-.}" && pwd)"
java "$here/tests/Verify.java" "$repo" "$here/tests/changed-files.txt" "$here/desktop-build/src/main/java/yio/tro/antiyoy/DesktopSmokeLauncher.java"
java "$here/tests/CompatTest.java" "$repo"

