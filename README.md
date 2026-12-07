# REA Cricut

Native Linux (no Wine) investigation and packaging notes for **Cricut Design Space 10.12.122** (Electron **43.8.3**), driven by REA reverse-engineering evidence.

## Docs

- [Linux Electron compatibility notes](docs/linux-electron-compatibility.md) — static findings (ASAR, helpers, IPC, stub plan)
- [Progress report (2026-11-30)](docs/progress-report-2026-11-30.md) — About → `UpdateComplete` → Home/Tabs proof
- [Linux installer plan](docs/linux-installer-plan.md) — branded native installer + patch workflow

## Status

**Proven:** disposable Linux Electron opens About; forced `UpdateComplete` opens Home + Tabs; font helper stub launches.

**Daily launcher:** `scripts/cricut-linux-daily-AppRun.sh` + `scripts/advance-past-about.mjs` (live install under `~/Documents/ChatGPT/REA Projects/work/cricut-linux-daily/`). See [Linux splash advance fix](docs/linux-splash-advance-fix.md) for the 2026-12-07 splash hang (broken advance helper).

**Next:** deterministic About gate (no CDP), then installer bundle with logo; canvas and Explore 3 stubs after that. Sign-in persistence still requires a first interactive login.
