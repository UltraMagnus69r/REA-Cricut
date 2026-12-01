# Cricut Design Space 10.12.122 — Linux Electron Compatibility Notes (Read-Only REA)

## Verdict

Design Space **10.12.122** is an Electron **43.8.3** shell. The main process launches Windows PE helpers over **stdio pipes with empty argv**. On Linux, `APPLICATION_PLATFORM` collapses to **`win32`**, so the app looks for `*.exe` under `./Resources/plugins/…`.

To test a blank canvas + simulated Explore 3 without Wine: run native Linux Electron 43.8.3 against this ASAR, and stub at least **`CricutLocalData.exe`** and **`CricutDevice.exe`** at the Windows plugin paths. Full Bridge/MATCUT wire framing for a convincing Explore 3 is still **unknown**.

---

## Artifact identity

- App version: **10.12.122**
- ASAR: `.../payload/resources/app.asar`
- ASAR SHA-256: `b295a54672751a0d6cbf55981b8d41d7af34da9ee5aae83551b4e7b3e810330d`
- `package.json`:
  - `name`: `cricut-design-space`
  - `main`: `cricut-ele-design-space\main.js`
- Electron version: **43.8.3** (from shipped app package `version` file)
- Architecture label in package: `win32-x64`

Electron entry / preload / config inside ASAR:

- `cricut-ele-design-space/main.js`
- `cricut-ele-design-space/preload.js`
- `cricut-ele-design-space/preload-plugin.js`
- `cricut-ele-design-space/config.bin` (opaque / encrypted; no useful plaintext)

Native helpers are **outside** the ASAR:

- `payload/resources/plugins/**` (Windows PE32 / PE32+)

Note: full REA AST analysis of the 10MB obfuscated `main.js` timed out. Helper/IPC literals were recovered from REA inventory + extract, then decoding the shipped obfuscator string table.

---

## Startup sequence (static)

1. Electron loads `package.json` → `cricut-ele-design-space/main.js`.
2. Config builds `NATIVE.PLUGIN_PATHS` when `NODEJS` is set.
3. Packaged (non-`SOURCE`) win32 map resolves helpers under:
   - `PATH_PLUGIN_ROOT` ≈ `./Resources/plugins`
4. BrowserWindows are created with:
   - `nodeIntegration: false`
   - `contextIsolation: false`
   - `preload` → `preload.js`
   - plugin UIs also use `preload-plugin.js`
5. After `app.whenReady()`, windows load ASAR apps via `file:` URLs:
   - `design-space-home`
   - `design-space-app`
   - `design-space-tabs`
   - login / about / etc.
6. Renderer uses `window.ipcBridge` / `window.ipcBridge.plugins` to start helpers **lazily** over IPC (not automatically at Electron boot).

---

## Windows-only / Linux-hostile branches

Observed from decoded main:

- `APPLICATION_PLATFORM = (os.platform() === 'darwin') ? 'osx' : 'win32'`
  - **Linux becomes `win32`**
- Helper suffix: `PLATFORM === 'win32' ? '.exe' : ''`
- Packaged paths use Windows-style names like `./device-common/CricutDevice` + `.exe`
- Spawn uses `windowsHide: true`
- `HARDWARE.PLATFORM` mapping: `win32` / `osx` / else `unknown`
- String `linux` exists in the bundle, but no dedicated Linux plugin path map was found

Inference: without patching platform detection, Linux stubs should impersonate the **win32 `.exe` layout**.

---

## Helper executables and launch args

### Packaged PLUGIN_PATHS (win32 / non-SOURCE)

Relative to `PATH_PLUGIN_ROOT` (`./Resources/plugins`):

| Key | Path |
|---|---|
| `CricutDevice` | `./device-common/CricutDevice.exe` |
| `CricutDeviceNext` | `./device-common-next/CricutDevice.exe` |
| `CricutDeviceIO` | `./cricut-device-io/CricutDeviceIO.exe` |
| `CricutLocalData` | `./local-data/CricutLocalData.exe` |
| `CricutCanvas` | `./canvas/CricutCanvas.exe` |
| `CricutMagick` | `./canvas/cricut-magick` (literal has no `.exe` in packaged map) |
| `CricutPathOperation` | `./path-operation/CricutPathOperation.exe` |
| `CricutSystemFont` | `./system-fonts/CricutSystemFont.exe` |
| `CricutSystemPrinter` | `./system-printer/CricutSystemPrinter.exe` |
| `CricutVulcanDevice` | `./plugin-vulcan/CricutVulcanDevice.exe` |

`SOURCE` builds use alternate kepler / `*-cli` paths under `windows` or `macos`.

### Spawn contract

From main plugin launcher (`child_process.spawn`, `_pluginExecPath`):

- Args: **`[]`** (empty)
- Options (logging path): `{ windowsHide: true, stdio: ['pipe', 'pipe', 'pipe'] }`
- Path construction: `join(PATH_ELECTRON_BIN, PATH_PLUGIN_ROOT, PLUGIN_PATHS[pluginKey])`
- Failure string: `Plugin Failed To Launch`

On-disk helpers matching those names exist under `payload/resources/plugins/`.

---

## IPC contract

### Preload (`cricut-ele-design-space/preload.js`)

Exposes:

- `window.ipcBridge`
- nested: `plugins`, `events`, `performance`, `update`

Important: preload methods take the **channel name as the first argument**. Channels are not hard-coded inside preload.

Device / cut–relevant plugin APIs:

- `pluginDeviceCommonStart`
- `pluginDeviceCommonStop`
- `pluginDeviceCommonRequest`
- `pluginDeviceCommonOnResponse`
- `pluginDeviceCommonOnClose`
- `pluginDeviceCommonVersion`
- `pluginDeviceCommonClearMatCutExecutionPlan`

Also present: LocalData / Vulcan / CDIO / Path / Font / Printer plugin APIs.

Machine UI helpers also exist, e.g.:

- `machinesUpdated` / `onMachinesUpdated`
- `machineFamilyUpdated`
- `lockMachine` / `unlockMachine` / `checkMachineIsLocked`

### Main channel strings (decoded; keys == wire names)

DeviceCommon:

- `PluginDeviceCommonStart`
- `PluginDeviceCommonStop`
- `PluginDeviceCommonRequest`
- `PluginDeviceCommonOnResponse`
- `PluginDeviceCommonOnClose`
- `PluginDeviceCommonVersion`
- `PluginDeviceCommonClearMatCutExecutionPlan`

LocalData / Vulcan / etc. have matching `Plugin…` channel names.

### Renderer (`design-space-app/main.js`)

- LocalData start:
  - `pluginLocalDataStart(PluginLocalDataStart, msg)`
  - requires `responseStartInteraction` or throws
- Device bridge start:
  - `startBridgeProcess(c) → pluginDeviceCommonStart(PluginDeviceCommonStart, c)`
- **Basic Cut**:
  - UI label for tool/art type `CUT` → `operationBasicCut`
  - **not** a dedicated IPC channel
- Actual cut path:
  - Bridge interactions like `riMATCUT*` / `PBCommonBridge` / `PBMatCutExecutionPlan`
  - carried over the DeviceCommon stdio session

Plugin window preload (`preload-plugin.js`):

- `CricutApplicationPlugin`
- channels: `APP_PLUGIN_METADATA`, `APP_PLUGIN_CONFIG`, `APP_PLUGIN_SHOWN`, `APP_PLUGIN_CLOSE`, `APP_PLUGIN_EXIT`

---

## Which helpers are required before a blank canvas can open?

| Helper | Role | Required for blank canvas? |
|---|---|---|
| (none at Electron boot) | Windows load ASAR renderers after `whenReady` | — |
| **`CricutLocalData.exe`** | Canvas/project local store; start expects `responseStartInteraction` | **Likely yes** for usable blank canvas / cache |
| **`CricutDevice.exe`** (or Next) | Discovery + Bridge + MATCUT | **No** for painting UI; **yes** for Explore 3 / cut |
| `CricutCanvas.exe` / `cricut-magick` | Native canvas/image ops | **Unknown** for blank open (renderer also has `CriCanvas.wasm.br`) |
| Font / printer / path / vulcan / DeviceIO | Secondary features | Not evidenced as canvas-open gates |

Unknowns:

- exact runtime order (whether DESIGN window opens before LocalData succeeds)
- whether LocalData failure hard-blocks canvas with a dialog

---

## Smallest Linux stub to test blank canvas + simulated Explore 3

Goal: prove Electron 43.8.3 + this ASAR can open a blank canvas and accept a fake Explore 3 **without Wine**.

1. Use Linux Electron **43.8.3**.
2. Point it at this app tree / `app.asar`, with `resources/plugins` beside it as expected.
3. Because platform collapses to win32, put stubs at Windows paths:
   - `resources/plugins/local-data/CricutLocalData.exe`
   - `resources/plugins/device-common/CricutDevice.exe`
   - make them executable; keep the `.exe` names
4. Stub process model for both:
   - ignore argv (always `[]`)
   - keep stdin/stdout open (`pipe`/`pipe`/`pipe`)
   - log raw frames for protocol RE
5. LocalData stub:
   - on `PluginLocalDataStart`, reply with something including **`responseStartInteraction`**
   - exact payload shape otherwise unknown
6. Device stub:
   - on `PluginDeviceCommonStart`, stay alive
   - on `PluginDeviceCommonRequest`, eventually emit discovery-ish content compatible with `PBCommonBridge.deviceList` / Explore 3 (Gandalf) naming
   - enough to satisfy `machinesUpdated` / machine picker
   - MATCUT/`riMATCUT*` can remain no-op until canvas + picker work
7. Out of scope for smallest stub:
   - magick / canvas / path / font / printer / vulcan / DeviceIO
   - real CDIO HID
   - real cut path

Optional later: patch `APPLICATION_PLATFORM` so Linux is not forced to `win32`, or add a real Linux path map. Not required for the first smoke test if stubs use `.exe` names.

---

## Still unknown

- Exact LocalData / DeviceCommon stdio framing (length-prefix / protobuf layout)
- Whether blank canvas hard-requires LocalData at runtime
- Whether `CricutCanvas.exe` is needed for empty canvas vs WASM-only
- Full Electron main-process graph from REA (analysis timeout on obfuscated 10MB bundle)
- Exact Explore 3 identity fields needed to pass picker / connect UI

---

## Key symbols / archive paths to cite

- `package.json` → `main: cricut-ele-design-space\main.js`
- `cricut-ele-design-space/main.js`
  - `PLUGIN_PATHS`
  - `_pluginExecPath`
  - `spawn(..., [], { windowsHide: true, stdio: ['pipe','pipe','pipe'] })`
  - `PluginDeviceCommonStart` / `PluginLocalDataStart` enum strings
- `cricut-ele-design-space/preload.js`
  - `window.ipcBridge`
  - `window.ipcBridge.plugins.pluginDeviceCommon*`
- `design-space-app/main.js`
  - `pluginLocalDataStart(PluginLocalDataStart, …)`
  - `startBridgeProcess → pluginDeviceCommonStart(PluginDeviceCommonStart, …)`
  - `CUT → operationBasicCut`
- Outside ASAR:
  - `resources/plugins/device-common/CricutDevice.exe`
  - `resources/plugins/local-data/CricutLocalData.exe`
  - other plugin EXEs listed above
