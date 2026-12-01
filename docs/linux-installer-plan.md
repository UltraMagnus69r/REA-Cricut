# Native Linux installer plan (no Wine)

Goal: ship a branded, installable **native** Design Space Linux shell we can keep patching, without Wine.

## Product unit

Freeze a reproducible runtime bundle:

- Electron **43.8.3** linux-x64
- Work ASAR (normalized `package.json` `main` path only at first)
- Plugin stub layout under `resources/plugins/**` (win32 `.exe` names — Linux still collapses to `win32`)
- Launcher script, `.desktop`, branded icon
- Original Windows ASAR stays **read-only evidence**; all patches live in work/overlay

## Milestone split

| Stage | Success criteria |
|---|---|
| Shell boots | App launches; About auto-passes; Home/Tabs open **without CDP** |
| Session | Browser login / welcome persists across relaunch |
| Canvas | `design-space-app` blank canvas |
| Device | Stub Explore 3 appears in picker / connect UI |
| Cut | Basic Cut UI → Bridge/MATCUT framing (hardware still optional) |

## About gate (must ship deterministic)

Natural `?update=true` + `checkForUpdate('AppStart')` hangs. Prefer one of:

1. Work-only patch / flag to skip AppStart update in About
2. Stub session/update path to emit `UPDATE_NOT_AVAILABLE` or `UPDATE_BLOCKED`
3. Lab-only CDP `UpdateComplete` (not for installer)

## Stub pack

Keep win32 path collapse for v0:

- `CricutSystemFont.exe`, `CricutLocalData.exe`, `CricutDevice.exe`, …
- Empty argv, stdio pipes, log frames
- Grow protocol from REA + observation, not guesswork

## Installer shape

Fastest path first:

1. Tarball or AppImage under `/opt/cricut-design-space-linux/` (or `~/.local/share/...`)
2. `.desktop` + icon sizes extracted from Windows/About assets via REA
3. `cricut-linux` launcher: user-data dir, helper log dir, no Wine
4. Flatpak later if sandbox fights helper spawn

## Patch workflow

Installed tree + `patches/` overlay:

- ASAR normalize / About skipUpdate
- Stub upgrades
- Optional later: real `linux` platform map instead of win32 collapse

Use REA `compare_artifacts` / function diffs when Cricut ships new 10.x builds.

## Explicit non-goals (yet)

- Wine wrapping
- Full PE helper decompile before shell installer exists
- Claiming Explore 3 / cut until stubs speak the real pipe protocol
