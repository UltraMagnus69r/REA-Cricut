# Linux splash advance fix (2026-12-07)

## Symptom

KDE menu **Cricut Design Space (Linux)** stuck on Starting Design Space…, or a later click did nothing / “completely failed to load”.

## Root causes (stacked)

1. **Broken advance helper (afternoon hang):** `advance-past-about.mjs` used a Python `r'''` string → `SyntaxError`, so CDP `UpdateComplete` never ran.
2. **Silent menu re-launch failure:** `AppRun` held an exclusive flock on FD 9 and spawned Electron without closing it. Electron inherited the lock; the next menu click exited immediately with no UI.
3. **Invisible windows on Plasma Wayland:** `--ozone-platform=x11` produced CDP “pages” with no pixels on either monitor. **`--ozone-platform=wayland`** is required for a real window.

`Missing Refresh Token` is expected until interactive Sign In; nothing to restore from Linux/Wine Local Storage.

## Fix

Live launcher: `~/Documents/ChatGPT/REA Projects/work/cricut-linux-daily/`

- Valid JS `advance-past-about.mjs` + `node --check` preflight
- Wayland ozone
- Close lock FD (`9>&-`) and release lock after launch; reclaim lock if a prior instance holds it
- Success gate: Home document `visibilityState=visible` with Sign In text (not CDP-only)

Repo copies: `scripts/cricut-linux-daily-AppRun.sh`, `scripts/advance-past-about.mjs`

## Verify (visible UI)

```bash
cricut-design-space-linux
# expect notify + window with Product Setup / Sign In
rg -n "final_home_visible_ok|SyntaxError|ozone=wayland" ~/.local/share/CricutDesignSpaceLinux/cricut-linux.log
```

George must **Sign In** once. If the window is behind Cursor, click the Cricut taskbar icon.

## Follow-on: native DeviceIO + DeviceCommon (no Wine)

USB Connection Failed on Explore 3 is separate from splash.

- Native CDIO: `scripts/cricut-device-io.py` + `cricut_device_io.desc` → `CricutDeviceIO.exe`
- Native CNV2 DeviceCommon: `scripts/cricut-device-common.py` + `cricut_device_common.desc` → `device-common/CricutDevice.exe`
- AES key capture: `scripts/cricut-crypto-hook.js` (Electron `NODE_OPTIONS=--require`) writes `bridge-aes.key`
- Framing: request = u32le + AES-256-ECB(PBCommonBridge); response = u32le + plaintext PBCommonBridge
- Enumerates Cricut `20d3:*` on `/dev/ttyACM*` as Explore 3 (`HELIUM2_MT`)

See coordinator store: `internal/ump-12-native-usb-deviceio.md`
