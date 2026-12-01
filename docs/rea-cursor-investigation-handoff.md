# REA, Cursor, and Cricut investigation handoff

This records the REA setup, the Cursor command sidebar, and the native Linux smoke tests for Cricut Design Space 10.12.122. The earlier [static compatibility notes](linux-electron-compatibility.md) cover helper paths and IPC symbols. The runtime results below refine those predictions.

## REA and Cursor setup

- Installed [official REA 7.0.0](https://github.com/morluto/rea/releases/tag/rea-agents-7.0.0). The source archive came from GitHub and the CLI came from the matching official `rea-agents` npm release.
- The system Node.js was 22.23.1. REA 7.0.0 requires at least 22.23.4 on the 22.x line, so the launcher uses a separate, checksum-verified Node.js 22.23.4 runtime. Verified that `rea --version` reports 7.0.0 from PATH.
- Registered REA in Cursor's user MCP configuration and preserved the existing server entries. Installed the bundled Cursor skill in the Cursor user skill directory.
- REA answered an MCP initialize request and listed its tools when launched directly. Cursor Agent initially reported a closed connection with a direct launch. A small local launcher forwarding stdin and stdout through pipes resolved that on this machine. Verified with `cursor-agent mcp list-tools rea`, which returned 274 tools. The user also confirmed Cursor Desktop showed the connection as live.
- The CLI runs individual REA commands in a terminal. The MCP connection lets Cursor Agent call REA tools directly and keep a REA session across tool calls.
- Useful checks are `rea --version`, `rea doctor --client cursor --json`, and `cursor-agent mcp list-tools rea`. A successful registration check and a live tool listing verify different parts of the setup.

## Cursor sidebar

Built and locally installed **REA Command Sidebar** 1.1.0, a Cursor extension for browsing REA commands and sending them to Cursor's integrated terminal.

- **Shortcuts** covers application overview, JavaScript/Electron inspection, Cursor setup diagnostics, CLI version, and general help. The two analysis shortcuts offer a local file or folder picker.
- **All commands** bundles the 221 entries exposed by the REA 7.0.0 CLI help, including the listed MCP subcommands. Search matches words in command names and descriptions.
- **Stage command** puts the command at a fresh Bash prompt so the user can add arguments. **Show help** stages the command with `--help`. Execution starts when the user presses Enter.
- Verified the installed extension version, catalog row count, multi-word search, command help, and terminal staging. The catalog is a snapshot of REA 7.0.0.

## Native Linux Electron smoke test

Target: Cricut Design Space **10.12.122**, using the official Linux x64 build of [Electron 43.8.3](https://github.com/electron/electron/releases/tag/v43.8.3). Verified the Electron download against the release checksum and verified the original ASAR SHA-256 as `b295a54672751a0d6cbf55981b8d41d7af34da9ee5aae83551b4e7b3e810330d`.

| Test | Observed result |
| --- | --- |
| Original ASAR in native Electron | Linux failed to resolve the manifest entry `cricut-ele-design-space\\main.js`. |
| Disposable ASAR copy with a normalized manifest entry | Electron entered the app's main process, which threw `Error Reading Config Params`. |
| Disposable copy with a case-sensitive `Resources` layout alias | The original packaged config could be found, and Electron opened a local **Cricut Design Space About** renderer at `cricut-app-design-space-about2/index.html?update=true`. |
| Logging-only LocalData and DeviceCommon stand-ins | No invocations were captured for those helpers during the observed startup window. |
| System-font helper startup | The app attempted to spawn `Resources/plugins/system-fonts/CricutSystemFont.exe` and raised `ENOENT`. With a logging-only stand-in at that path, the error did not recur. The stand-in recorded zero arguments and no stdin bytes during the observation window. |
| About renderer inspection | An early DevTools snapshot showed the About title, empty visible body text, and zero canvas elements. A later diagnostic launch hit a Chromium sandbox-host error in the execution environment. |
| Targeted REA analysis | REA's structure-only analysis of `cricut-app-design-space-about2/main.js` returned `unreadable_output`. The JavaScript worker closed its output before sending a terminal response. |

The ASAR manifest edit and integrity metadata update were confined to a disposable copy. The original ASAR was read-only. The helper stand-ins recorded invocation and bounded stdin without sending protocol responses. The smoke tests used disposable profiles with offline DNS settings and no physical Cricut hardware interaction.

**Current status:** A native Electron process reached the local About renderer. A blank canvas, Explore 3 discovery, and helper wire framing remain unverified. The search for the startup blocker found that the main process opens the About window with `update: true` and registers an `UpdateComplete` handler that leads toward startup navigation. Why the renderer failed to advance in the test remains open. The screenshot establishes that the system-font helper is invoked during at least one startup path. Whether a functioning font helper is required to reach the canvas remains open.

## Copy-ready prompt for Cursor Agent

Open the local REA Projects workspace in Cursor and paste:

```text
Use the connected REA MCP tools to continue the Cricut Design Space 10.12.122 native Linux Electron compatibility investigation. Read docs/linux-electron-compatibility.md and this handoff for the evidence already collected.

If present in the local workspace, inspect work/cricut-font-renderers.json, work/cricut-font-check.log, and work/rea-about-structure.json. The disposable Electron 43.8.3 copy reached cricut-app-design-space-about2/index.html?update=true. A logging-only CricutSystemFont.exe stand-in launched with zero arguments and recorded no stdin during the observation window. A blank canvas and simulated Explore 3 are still unverified.

Use REA to extract and inspect the smallest relevant About renderer files and IPC references. The previous structure-only analysis returned unreadable_output. Start from the main process's UpdateComplete handler and locate the renderer-side condition and call that normally advance startup. Distinguish observed behavior from inferences and record file paths and symbols.

Keep the original ASAR read-only. Limit test edits to a disposable copy under work/, use a fresh test profile, and leave physical hardware disconnected. If the evidence supports a focused startup test, run one and report what happened and the next concrete blocker.
```
