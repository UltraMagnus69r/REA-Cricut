#!/usr/bin/bash
set -euo pipefail

WORK="/home/g/Documents/ChatGPT/REA Projects/work"
DAILY="$WORK/cricut-linux-daily"
ELECTRON_DIR="$WORK/electron-43.8.3"
ELECTRON_BIN="$ELECTRON_DIR/electron"
HELPER_SRC="$WORK/cricut-helper-probe.py"
PROFILE="${CRICUT_PROFILE:-$HOME/.local/share/CricutDesignSpaceLinux}"
LOG="$PROFILE/cricut-linux.log"
LOCK="$PROFILE/.cricut-linux-daily.lock"
ADVANCE="$DAILY/advance-past-about.mjs"

mkdir -p "$PROFILE"
exec 9>"$LOCK"
if ! flock -n 9; then
  echo "cricut-linux-daily: another launcher holds $LOCK" >&2
  exit 1
fi

# Fail fast if the About-advance helper cannot even parse (this hung splash on 2026-12-07).
if ! node --check "$ADVANCE" >/dev/null 2>&1; then
  echo "cricut-linux-daily: $ADVANCE failed node --check; refusing to leave splash stuck" >&2
  node --check "$ADVANCE" >&2 || true
  exit 1
fi

# Refresh helper stubs (Python probes standing in for Win32 helper EXEs).
cp -f "$HELPER_SRC" "$ELECTRON_DIR/resources/plugins/system-fonts/CricutSystemFont.exe"
cp -f "$HELPER_SRC" "$ELECTRON_DIR/resources/plugins/local-data/CricutLocalData.exe"
cp -f "$HELPER_SRC" "$ELECTRON_DIR/resources/plugins/device-common/CricutDevice.exe"
chmod +x \
  "$ELECTRON_DIR/resources/plugins/system-fonts/CricutSystemFont.exe" \
  "$ELECTRON_DIR/resources/plugins/local-data/CricutLocalData.exe" \
  "$ELECTRON_DIR/resources/plugins/device-common/CricutDevice.exe"

# Kill prior Electron instances bound to this profile.
pkill -9 -f -- "--user-data-dir=$PROFILE" 2>/dev/null || true
pkill -9 -f "$ELECTRON_BIN" 2>/dev/null || true
sleep 0.4

rm -f "$PROFILE"/SingletonLock "$PROFILE"/SingletonCookie "$PROFILE"/SingletonSocket "$PROFILE"/DevToolsActivePort

export CRICUT_HELPER_LOG_DIR="${CRICUT_HELPER_LOG_DIR:-$PROFILE/helper-logs}"
mkdir -p "$CRICUT_HELPER_LOG_DIR"
export ELECTRON_ENABLE_LOGGING=1
: >"$LOG"

cd "$ELECTRON_DIR"
setsid -f ./electron \
  --user-data-dir="$PROFILE" \
  --remote-debugging-port=0 \
  --no-first-run \
  --disable-gpu-sandbox \
  --ozone-platform=x11 \
  . >>"$LOG" 2>&1

# Wait for DevToolsActivePort
port=""
for _ in $(seq 1 80); do
  if [[ -f "$PROFILE/DevToolsActivePort" ]]; then
    port="$(head -n1 "$PROFILE/DevToolsActivePort" || true)"
    if [[ "$port" =~ ^[0-9]+$ ]]; then
      break
    fi
  fi
  sleep 0.25
done
if [[ -z "${port:-}" || ! "$port" =~ ^[0-9]+$ ]]; then
  echo "cricut-linux-daily: DevToolsActivePort not ready; see $LOG" >&2
  exit 1
fi

# Advance past About update gate; dismiss system-requirements alert; raise Home/Sign In.
node "$ADVANCE" "$PROFILE" >>"$LOG" 2>&1 || {
  echo "cricut-linux-daily: advance-past-about failed; see $LOG" >&2
  exit 1
}

# Verify Electron still alive for this profile.
alive=0
if pgrep -af -- "--user-data-dir=$PROFILE" 2>/dev/null | grep -q '[e]lectron'; then
  alive=1
elif pgrep -af "$ELECTRON_BIN" 2>/dev/null | grep -q .; then
  alive=1
fi
if [[ "$alive" -ne 1 ]]; then
  echo "cricut-linux-daily: electron exited after advance; see $LOG" >&2
  exit 1
fi

echo "cricut-linux-daily: Home/Tabs + Sign In should be up (devtools port $port); log=$LOG"
echo "cricut-linux-daily: if the window is behind another app, click the Cricut taskbar icon once."
