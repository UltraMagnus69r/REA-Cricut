# Linux splash advance fix (2026-12-07)

## Symptom

App menu **Cricut Design Space (Linux)** showed Checking for updates → Starting Design Space… (v10.12.122), hung ~40s, closed with X. No error UI.

## Root cause

Under the splash the app was on About `about2/index.html?update=true`. The daily launcher is supposed to CDP-invoke `UpdateComplete` via `advance-past-about.mjs`. That helper was broken by a Python `r'''…'''` raw string embedded in a `.mjs` file (`SyntaxError: Unexpected string`), so advance never ran and the splash never progressed.

`Missing Refresh Token` lines are expected with an empty auth store; they are not the splash hang. No refresh token exists in the Linux profile or the Wine Design Space Local Storage on this box.

## Fix

- Replace the invalid `r'''` with a JS template literal in `advance-past-about.mjs`.
- Add `node --check` preflight in `cricut-linux-daily/AppRun` so a parse-broken advance fails closed instead of leaving a stuck splash.
- Canonical copies live in this repo under `scripts/`; the live menu launcher still points at `~/Documents/ChatGPT/REA Projects/work/cricut-linux-daily/AppRun`.

## Verify

```bash
cricut-design-space-linux
# expect: "Home/Tabs + Sign In should be up"
# UI: leave splash; Home/welcome with Sign In (or already-signed home after login)
rg -n "SyntaxError|home_tabs_open|invoke" ~/.local/share/CricutDesignSpaceLinux/cricut-linux.log
```

George must sign in once in the Linux app; no token can be restored from local storage.
