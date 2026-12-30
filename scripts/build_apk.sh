#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
WEB_DIR="$REPO_ROOT/app/web"
ANDROID_DIR="$WEB_DIR/android"
OUT_DIR="$REPO_ROOT/dist"
OUT_APK="$OUT_DIR/DualMarketScanner.apk"

# Resolve JAVA_HOME (prefer Homebrew openjdk@21, fallback to macOS java_home)
if [[ -z "${JAVA_HOME:-}" ]]; then
  if [[ -d "/opt/homebrew/opt/openjdk@21/libexec/openjdk.jdk/Contents/Home" ]]; then
    export JAVA_HOME="/opt/homebrew/opt/openjdk@21/libexec/openjdk.jdk/Contents/Home"
  elif [[ -d "/usr/local/opt/openjdk@21/libexec/openjdk.jdk/Contents/Home" ]]; then
    export JAVA_HOME="/usr/local/opt/openjdk@21/libexec/openjdk.jdk/Contents/Home"
  elif command -v /usr/libexec/java_home >/dev/null 2>&1; then
    export JAVA_HOME="$(/usr/libexec/java_home -v 21 2>/dev/null || /usr/libexec/java_home 2>/dev/null || true)"
  fi
fi

if [[ -z "${JAVA_HOME:-}" || ! -x "$JAVA_HOME/bin/java" ]]; then
  echo "ERROR: JDK not found. Install with: brew install openjdk@21" >&2
  exit 1
fi

export PATH="$JAVA_HOME/bin:$PATH"
export ANDROID_HOME="${ANDROID_HOME:-$HOME/Library/Android/sdk}"
export ANDROID_SDK_ROOT="$ANDROID_HOME"

if [[ ! -d "$ANDROID_HOME" ]]; then
  echo "ERROR: Android SDK not found at $ANDROID_HOME" >&2
  exit 1
fi

echo "=== Building DualMarket Scanner Android APK ==="
echo "JAVA_HOME:    $JAVA_HOME"
echo "ANDROID_HOME: $ANDROID_HOME"

echo "1/4 Building web bundle..."
npm --prefix "$WEB_DIR" run build

echo "2/4 Syncing Capacitor Android project..."
(cd "$WEB_DIR" && npx cap sync android)

echo "sdk.dir=$ANDROID_HOME" > "$ANDROID_DIR/local.properties"

echo "3/4 Compiling debug APK via Gradle..."
(cd "$ANDROID_DIR" && ./gradlew assembleDebug)

BUILT_APK="$ANDROID_DIR/app/build/outputs/apk/debug/app-debug.apk"
if [[ ! -f "$BUILT_APK" ]]; then
  echo "ERROR: Expected APK not found at $BUILT_APK" >&2
  exit 1
fi

echo "4/4 Copying APK to dist/..."
mkdir -p "$OUT_DIR"
cp "$BUILT_APK" "$OUT_APK"

echo ""
echo "APK ready: $OUT_APK"
ls -lh "$OUT_APK"
echo "Install to connected Android phone: adb install -r dist/DualMarketScanner.apk"
