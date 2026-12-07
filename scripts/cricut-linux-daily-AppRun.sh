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
# Plasma Wayland: --ozone-platform=x11 creates ghost windows (CDP "visible", zero pixels on screen).
OZONE_PLATFORM="${CRICUT_OZONE_PLATFORM:-wayland}"
# Optional main-process inspect for forced BrowserWindow.show (off by default; can fight Wayland visibility).
INSPECT_PORT="${CRICUT_INSPECT_PORT:-}"
if [[ -n "$INSPECT_PORT" ]]; then
  export CRICUT_INSPECT_PORT="$INSPECT_PORT"
fi

mkdir -p "$PROFILE"
export CRICUT_HELPER_LOG_DIR="${CRICUT_HELPER_LOG_DIR:-$PROFILE/helper-logs}"
mkdir -p "$CRICUT_HELPER_LOG_DIR"
exec 9>"$LOCK"
if ! flock -n 9; then
  # Prior Electron often inherits this lock FD; menu re-launch then fails with no UI.
  echo "cricut-linux-daily: reclaiming $LOCK from a prior instance" >&2
  pkill -9 -f -- "--user-data-dir=$PROFILE" 2>/dev/null || true
  pkill -9 -f "$ELECTRON_BIN" 2>/dev/null || true
  sleep 0.6
  if ! flock -n 9; then
    echo "cricut-linux-daily: could not acquire $LOCK; see $LOG" >&2
    exit 1
  fi
fi

# Fail fast if the About-advance helper cannot even parse (this hung splash on 2026-12-07).
if ! node --check "$ADVANCE" >/dev/null 2>&1; then
  echo "cricut-linux-daily: $ADVANCE failed node --check; refusing to leave splash stuck" >&2
  node --check "$ADVANCE" >&2 || true
  exit 1
fi

# Refresh helper stubs (Python probes standing in for Win32 helper EXEs).
# DeviceCommon is NOT a stub — native CNV2 bridge below.
cp -f "$HELPER_SRC" "$ELECTRON_DIR/resources/plugins/system-fonts/CricutSystemFont.exe"
cp -f "$HELPER_SRC" "$ELECTRON_DIR/resources/plugins/local-data/CricutLocalData.exe"
chmod +x \
  "$ELECTRON_DIR/resources/plugins/system-fonts/CricutSystemFont.exe" \
  "$ELECTRON_DIR/resources/plugins/local-data/CricutLocalData.exe"

# Native Linux DeviceIO (CDIO) + DeviceCommon (CNV2) — NEVER Wine.
REPO_SCRIPTS="${CRICUT_REPO_SCRIPTS:-/home/g/Projects/rea-cricut/scripts}"
CDIO_SRC="$REPO_SCRIPTS/cricut-device-io.py"
CDIO_DESC="$REPO_SCRIPTS/cricut_device_io.desc"
CDIO_DIR="$ELECTRON_DIR/resources/plugins/cricut-device-io"
COMMON_SRC="$REPO_SCRIPTS/cricut-device-common.py"
COMMON_DESC="$REPO_SCRIPTS/cricut_device_common.desc"
COMMON_DIR="$ELECTRON_DIR/resources/plugins/device-common"
CRYPTO_HOOK="$REPO_SCRIPTS/cricut-crypto-hook.js"
if [[ ! -f "$CDIO_SRC" || ! -f "$CDIO_DESC" ]]; then
  echo "cricut-linux-daily: missing native DeviceIO at $CDIO_SRC / $CDIO_DESC" >&2
  exit 1
fi
if [[ ! -f "$COMMON_SRC" || ! -f "$COMMON_DESC" || ! -f "$CRYPTO_HOOK" ]]; then
  echo "cricut-linux-daily: missing native DeviceCommon at $COMMON_SRC / $COMMON_DESC / $CRYPTO_HOOK" >&2
  exit 1
fi
mkdir -p "$CDIO_DIR" "$COMMON_DIR"
cp -f "$CDIO_SRC" "$CDIO_DIR/CricutDeviceIO.exe"
cp -f "$CDIO_DESC" "$CDIO_DIR/cricut_device_io.desc"
cp -f "$COMMON_SRC" "$COMMON_DIR/CricutDevice.exe"
cp -f "$COMMON_DESC" "$COMMON_DIR/cricut_device_common.desc"
# Hook must live on a space-free path: NODE_OPTIONS --require cannot quote paths.
HOOK_RUNTIME="${CRICUT_CRYPTO_HOOK_RUNTIME:-$HOME/.local/share/CricutDesignSpaceLinux/cricut-crypto-hook.js}"
mkdir -p "$(dirname "$HOOK_RUNTIME")"
cp -f "$CRYPTO_HOOK" "$HOOK_RUNTIME"
chmod +x "$CDIO_DIR/CricutDeviceIO.exe" "$COMMON_DIR/CricutDevice.exe"
# Hard ban: do not invoke wine for DeviceIO / DeviceCommon / Design Space.
pkill -9 -f 'wine.*(Cricut|Design Space|device-io|device-common|CricutDevice|mono)' 2>/dev/null || true
pkill -9 -f 'wineserver' 2>/dev/null || true
export CRICUT_DEVICE_IO_DESC="$CDIO_DIR/cricut_device_io.desc"
export CRICUT_DEVICE_COMMON_DESC="$COMMON_DIR/cricut_device_common.desc"
export CRICUT_BRIDGE_AES_KEY_FILE="${CRICUT_BRIDGE_AES_KEY_FILE:-$PROFILE/helper-logs/bridge-aes.key}"
export CRICUT_CRYPTO_HOOK_LOG="${CRICUT_CRYPTO_HOOK_LOG:-$PROFILE/helper-logs/crypto-hook.log}"
# Publish AES key for DeviceCommon by hooking createCipheriv in the Electron main process.
# HOOK_RUNTIME is under $HOME (no spaces) so NODE_OPTIONS --require is safe.
export NODE_OPTIONS="--require ${HOOK_RUNTIME}"
export WINEDLLOVERRIDES="disabled"
# Ensure serial node is group-accessible when present.
if [[ -e /dev/ttyACM0 ]]; then
  if [[ ! -r /dev/ttyACM0 || ! -w /dev/ttyACM0 ]]; then
    echo "cricut-linux-daily: /dev/ttyACM0 not RW for $(id -un); add user to dialout or install udev rule" >&2
  fi
fi

# Kill prior Electron instances bound to this profile.
pkill -9 -f -- "--user-data-dir=$PROFILE" 2>/dev/null || true
pkill -9 -f "$ELECTRON_BIN" 2>/dev/null || true
sleep 0.4

rm -f "$PROFILE"/SingletonLock "$PROFILE"/SingletonCookie "$PROFILE"/SingletonSocket "$PROFILE"/DevToolsActivePort

mkdir -p "$CRICUT_HELPER_LOG_DIR"
export ELECTRON_ENABLE_LOGGING=1
# Prefer Wayland on Plasma; X11 ozone previously mapped invisible windows.
export ELECTRON_OZONE_PLATFORM_HINT="$OZONE_PLATFORM"
: >"$LOG"

cd "$ELECTRON_DIR"
# 9>&- : do NOT let Electron inherit the exclusive launcher lock FD.
INSPECT_ARGS=()
if [[ -n "${INSPECT_PORT}" ]]; then
  INSPECT_ARGS=(--inspect=127.0.0.1:"$INSPECT_PORT")
fi
setsid -f ./electron \
  "${INSPECT_ARGS[@]}" \
  --user-data-dir="$PROFILE" \
  --remote-debugging-port=0 \
  --no-first-run \
  --disable-gpu-sandbox \
  --ozone-platform="$OZONE_PLATFORM" \
  . 9>&- >>"$LOG" 2>&1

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

# Release launcher lock so a later menu click can reclaim instead of silent-failing.
exec 9>&-

if command -v notify-send >/dev/null 2>&1; then
  notify-send -a "Cricut Design Space" "Design Space ready" "Sign In / Product Setup should be on screen. If not, check the taskbar." || true
fi

echo "cricut-linux-daily: Home/Tabs + Sign In should be up (ozone=$OZONE_PLATFORM, devtools port $port); log=$LOG"
echo "cricut-linux-daily: if the window is behind another app, click the Cricut taskbar icon once."
