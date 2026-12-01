# REA Cricut Design Space — Linux Native Progress Report

Date: 2026-11-30  
Target: Cricut Design Space **10.12.122** (Electron **43.8.3**)  
Goal: Native Linux (no Wine) — blank canvas + simulated Explore 3 eventually; current work = startup/About gate + packaging direction  
Repo: https://github.com/UltraMagnus69r/REA-Cricut  

Original ASAR (read-only): `.../payload/resources/app.asar`  
SHA-256: `b295a54672751a0d6cbf55981b8d41d7af34da9ee5aae83551b4e7b3e810330d`  
Work tree (mutable tests only): `/home/g/Documents/ChatGPT/REA Projects/work/`

## Executive summary

Design Space 10.12.122 is an Electron 43.8.3 app. On Linux, platform detection collapses to **win32**, so helpers are expected as Windows-named `.exe` under `./Resources/plugins` with empty argv and stdio pipes.

We proved the About → home/design gate: main process IPC **`UpdateComplete`** opens Home + Tabs. Natural About startup with `?update=true` often sticks on the update check. Forcing `UpdateComplete` via CDP from the About renderer successfully opens:

- `design-space-home/...#/home?checkForDeferred=true&appStart=true`  
  (on relaunch/sign-out path: `#/welcome?returnUrl=...`)
- `design-space-tabs/index.html`

User observed browser sign-in after Home opened. Logging-only `CricutSystemFont.exe` stub launches (empty stdin). Blank canvas and simulated Explore 3 remain unverified.

## REA methods used

- Opened original ASAR read-only via `user-rea` MCP
- Inventory + `extract_artifact` for main, preload, about2 (structure analysis of about2 returned `unreadable_output`; extracted files instead)
- Decoded obfuscated main string table (`UpdateComplete`, About URL params, plugin paths, `openDesignWindow`)
- Work-only Electron 43.8.3 Linux run + helper probe stubs under `resources/plugins`
- CDP observation / forced `UpdateComplete` test under fresh profile

## Startup / About gate (evidence)

1. Main opens About: `openNewWindow('ABOUT', { params: { update: true } })` → `about2/index.html?update=true`
2. About `_configureAndLaunchApp` (`BROWSER_BASED_LOGIN` default false):
   - Wait for updateState type `UPDATE_NOT_AVAILABLE` | `UPDATE_BLOCKED` | `ERROR`
   - System requirements alert
   - `ipcBridge.update.UpdateComplete('UpdateComplete')`
   - With `?update`: `checkForUpdate('AppStart')` in `_preAuthenticationSteps`
3. Main `UpdateComplete` handler:
   - `openDesignWindow` with hash `/home?checkForDeferred=true&appStart=true`
   - Hide About after ~3s
   - `clearOlderUpdates` after ~15s
4. About also calls `UpdateComplete` after failed foreground update (delayed) and on `BROWSER_BASED_LOGIN` auth success paths; `skipUpdate=true` is used on some auth reload URLs

## Focused test results

- Profile: `work/cricut-updatecomplete-profile` (fresh for first test)
- Disposable Electron: `work/electron-43.8.3` (ASAR main path normalized `\` → `/` only)
- Stubs: work helper probe as `CricutSystemFont.exe` (and device/local-data stubs present)
- CDP invoke `UpdateComplete` from About → Home + Tabs opened (`work/cricut-updatecomplete-result.json`)
- Relaunch + same advance → Home at `#/welcome` (sign-in wall)
- Font stub: multiple launches, empty stdin
- Physical hardware: disconnected throughout

## Still unverified / unknowns

- Natural (non-CDP) path: AppStart update check reaching a terminal state so `UpdateComplete` fires alone
- Home UI fully usable after browser login / session persistence
- `design-space-app` blank canvas
- LocalData / Device helper real protobuf/pipe framing
- Simulated Explore 3 discovery/connect
- Basic Cut end-to-end
- `config.bin` contents

## Key work artifacts

- `cricut-font-renderers.json` — confirmed About URL `?update=true`
- `cricut-font-check.log` — earlier About-only run
- `rea-about-structure.json` — REA `unreadable_output` on about structure analysis
- `rea-extract-about/` — extracted about2 `index.html` + `main.js`
- `cricut-updatecomplete-result.json` — CDP `UpdateComplete` → Home/Tabs proof
- `observe-updatecomplete.mjs` / `advance-past-about.mjs` — lab automation
- `electron-43.8.3/` — disposable native runtime
