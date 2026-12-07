import { readFile } from 'node:fs/promises';
import { setTimeout as delay } from 'node:timers/promises';
import { execFile } from 'node:child_process';
import { promisify } from 'node:util';

const execFileAsync = promisify(execFile);

const profile = process.argv[2];
if (!profile) {
  console.error('usage: advance-past-about.mjs <user-data-dir>');
  process.exit(2);
}

const INSPECT_PORT = Number(process.env.CRICUT_INSPECT_PORT || 9339);

async function waitInspect() {
  for (let i = 0; i < 80; i++) {
    try {
      const list = await (await fetch(`http://127.0.0.1:${INSPECT_PORT}/json/list`)).json();
      if (Array.isArray(list) && list[0]?.webSocketDebuggerUrl) return list[0].webSocketDebuggerUrl;
    } catch {}
    await delay(250);
  }
  throw new Error(`main --inspect port ${INSPECT_PORT} not ready`);
}

async function showHomeHideAbout() {
  // CDP "pages open" is not enough on Plasma Wayland: About splash can stay on top while Home stays hidden.
  const wsUrl = await waitInspect();
  const session = connect(wsUrl);
  await session.ready;
  await session.request('Runtime.enable');

  const runShow = () =>
    session.request('Runtime.evaluate', {
      expression: `(function () {
        const { BrowserWindow, screen } = process.mainModule.require('electron');
        const displays = screen.getAllDisplays().slice().sort((a, b) => b.bounds.y - a.bounds.y);
        // Prefer the bottom-most display (George's HDMI work screen on this dual setup).
        const target = displays[0] || screen.getPrimaryDisplay();
        const out = [];
        for (const w of [...BrowserWindow.getAllWindows()]) {
          const title = w.getTitle() || '';
          const before = { title, visible: w.isVisible(), bounds: w.getBounds() };
          if (/v10\\./i.test(title)) {
            // Do NOT destroy About — that tears down shared state Home still needs.
            try {
              w.hide();
              w.setBounds({ x: -4000, y: -4000, width: 200, height: 200 });
            } catch {}
            out.push({ action: 'hide_about_offscreen', before });
            continue;
          }
          try {
            if (w.isMinimized()) w.restore();
            const width = Math.min(Math.max(w.getBounds().width || 1056, 1000), target.bounds.width - 80);
            const height = Math.min(Math.max(w.getBounds().height || 810, 760), target.bounds.height - 80);
            const x = target.bounds.x + Math.floor((target.bounds.width - width) / 2);
            const y = target.bounds.y + Math.floor((target.bounds.height - height) / 2);
            w.setBounds({ x, y, width, height });
            w.show();
            w.focus();
            w.moveTop();
            w.setAlwaysOnTop(true);
            out.push({
              action: 'show_home',
              before,
              after: { title, visible: w.isVisible(), bounds: w.getBounds(), display: target.bounds },
            });
          } catch (e) {
            out.push({ action: 'show_err', before, err: String(e) });
          }
        }
        const visibleHome = BrowserWindow.getAllWindows().some(
          (w) => w.isVisible() && !/v10\\./i.test(w.getTitle() || ''),
        );
        return { ok: visibleHome, steps: out, titles: BrowserWindow.getAllWindows().map((w) => w.getTitle()) };
      })()`,
      returnByValue: true,
      includeCommandLineAPI: true,
    });

  let last;
  for (let i = 0; i < 12; i++) {
    const result = await runShow();
    last = result.result?.result?.value;
    console.log('show_home', i, JSON.stringify(last));
    if (last?.ok) {
      // Keep Home on top briefly; About sometimes respawns/re-shows after UpdateComplete.
      await delay(500);
      const still = await session.request('Runtime.evaluate', {
        expression: `(function () {
          const { BrowserWindow } = process.mainModule.require('electron');
          for (const w of [...BrowserWindow.getAllWindows()]) {
            const title = w.getTitle() || '';
            if (/v10\\./i.test(title)) {
              try {
                w.hide();
                w.setBounds({ x: -4000, y: -4000, width: 200, height: 200 });
              } catch {}
            }
          }
          const homes = BrowserWindow.getAllWindows().filter((w) => !/v10\\./i.test(w.getTitle() || ''));
          const target = process.mainModule
            .require('electron')
            .screen.getAllDisplays()
            .slice()
            .sort((a, b) => b.bounds.y - a.bounds.y)[0];
          for (const w of homes) {
            try {
              const width = Math.min(1000, target.bounds.width - 80);
              const height = Math.min(760, target.bounds.height - 80);
              w.setBounds({
                x: target.bounds.x + Math.floor((target.bounds.width - width) / 2),
                y: target.bounds.y + Math.floor((target.bounds.height - height) / 2),
                width,
                height,
              });
              w.show();
              w.focus();
              w.moveTop();
            } catch {}
          }
          return {
            ok: homes.some((w) => w.isVisible() && w.getBounds().y >= 1000),
            titles: BrowserWindow.getAllWindows().map((w) => w.getTitle()),
            visible: BrowserWindow.getAllWindows().map((w) => [w.getTitle(), w.isVisible(), w.getBounds()]),
          };
        })()`,
        returnByValue: true,
        includeCommandLineAPI: true,
      });
      const held = still.result?.result?.value;
      console.log('show_hold', JSON.stringify(held));
      if (held?.ok) {
        await session.request('Runtime.evaluate', {
          expression: `(function () {
            const { BrowserWindow } = process.mainModule.require('electron');
            for (const w of BrowserWindow.getAllWindows()) {
              try { w.setAlwaysOnTop(false); } catch {}
            }
            return true;
          })()`,
          returnByValue: true,
          includeCommandLineAPI: true,
        });
        session.ws.close();
        return held;
      }
    }
    await delay(400);
  }
  session.ws.close();
  throw new Error('BrowserWindow.show did not keep a non-About window visible');
}

async function waitPort() {
  for (let i = 0; i < 80; i++) {
    try {
      const port = parseInt(await readFile(profile + '/DevToolsActivePort', 'utf8'), 10);
      if (Number.isFinite(port)) return port;
    } catch {}
    await delay(250);
  }
  throw new Error('DevTools port not ready');
}

async function listPages(port) {
  return (await (await fetch('http://127.0.0.1:' + port + '/json/list')).json()).filter(
    (p) => p.type === 'page',
  );
}

function connect(wsUrl) {
  const ws = new WebSocket(wsUrl);
  let id = 0;
  const pending = new Map();
  const ready = new Promise((resolve, reject) => {
    ws.addEventListener('open', resolve, { once: true });
    ws.addEventListener('error', reject, { once: true });
  });
  ws.addEventListener('message', ({ data }) => {
    const message = JSON.parse(data);
    if (pending.has(message.id)) {
      pending.get(message.id)(message);
      pending.delete(message.id);
    }
  });
  const request = (method, params = {}) =>
    new Promise((resolve) => {
      const key = ++id;
      pending.set(key, resolve);
      ws.send(JSON.stringify({ id: key, method, params }));
    });
  return { ws, ready, request };
}

async function raiseCricutWindows() {
  // Best-effort raise on Plasma Wayland (and X11 if tools exist). Never fail the advance.
  try {
    const { stdout } = await execFileAsync(
      'bash',
      [
        '-lc',
        `
set +e
for cmd in 'wmctrl -a Cricut' 'xdotool search --name Cricut windowactivate %@'; do
  bin=\${cmd%% *}
  command -v "\$bin" >/dev/null 2>&1 || continue
  eval "\$cmd" >/dev/null 2>&1 && echo "raised_via \$bin"
done
# Plasma 6 KWin: activate any window whose caption mentions Cricut/Design Space.
SCRIPT=\$(mktemp /tmp/kwin-raise-cricut.XXXXXX.js)
cat >"\$SCRIPT" <<'KWIN'
const clients = workspace.windowList();
for (const c of clients) {
  const title = (c.caption || '') + ' ' + (c.resourceClass || '');
  if (!/cricut|design space/i.test(title)) continue;
  if (c.minimized) c.minimized = false;
  workspace.activeWindow = c;
  print('kwin_raised|' + c.caption);
}
KWIN
if command -v qdbus-qt6 >/dev/null 2>&1; then
  NUM=\$(qdbus-qt6 org.kde.KWin /Scripting org.kde.kwin.Scripting.loadScript "\$SCRIPT" 2>/dev/null)
  if [[ -n "\$NUM" ]]; then
    qdbus-qt6 org.kde.KWin /Scripting/Script\$NUM org.kde.kwin.Script.run >/dev/null 2>&1
    echo "kwin_script \$NUM"
  fi
fi
rm -f "\$SCRIPT"
`,
      ],
      { timeout: 8000 },
    );
    console.log('raise', (stdout || '').trim() || 'noop');
  } catch (e) {
    console.log('raise_skip', String(e).slice(0, 160));
  }
}

const port = await waitPort();
let about;
for (let i = 0; i < 120 && !about; i++) {
  const pages = await listPages(port);
  if (pages.some((p) => /design-space-home/.test(p.url))) {
    console.log('home_already_open');
    await raiseCricutWindows();
    process.exit(0);
  }
  about = pages.find((p) => /about2\/index\.html/.test(p.url));
  if (!about) await delay(500);
}
if (!about) throw new Error('About page not found');

const session = connect(about.webSocketDebuggerUrl);
await session.ready;
await session.request('Runtime.enable');
await session.request('Page.enable');

for (let i = 0; i < 90; i++) {
  const ready = await session.request('Runtime.evaluate', {
    expression: `({
      hasAppAbout: !!document.querySelector('app-about'),
      update: typeof window.ipcBridge?.update?.UpdateComplete,
      body: (document.body?.innerText || '').slice(0, 400),
    })`,
    returnByValue: true,
  });
  const v = ready.result?.result?.value;
  if (v?.hasAppAbout && v?.update === 'function') {
    console.log('about_ready', JSON.stringify({ body: v.body?.slice(0, 180) }));
    break;
  }
  await delay(500);
}

// Dismiss "You might experience problems running Design Space" if it still appears.
for (let i = 0; i < 10; i++) {
  const clickOk = await session.request('Runtime.evaluate', {
    expression: `(() => {
      const body = document.body?.innerText || '';
      const hasAlert = /minimum system requirements|might experience problems/i.test(body);
      const btn =
        document.querySelector('[data-test-id="SystemRequirementsAlert-Close-Button"]') ||
        [...document.querySelectorAll('button')].find((el) => /^(OK|Ok)$/i.test((el.innerText || '').trim()));
      if (!btn) return { clicked: false, hasAlert };
      btn.click();
      return { clicked: true, hasAlert, text: (btn.innerText || '').trim() };
    })()`,
    returnByValue: true,
  });
  const v = clickOk.result?.result?.value;
  console.log('sysreq_ok', JSON.stringify(v));
  if (v?.clicked || !v?.hasAlert) break;
  await delay(300);
}

const inv = await session.request('Runtime.evaluate', {
  expression: `(async () => {
    await window.ipcBridge.update.UpdateComplete('UpdateComplete');
    return 'ok';
  })()`,
  awaitPromise: true,
  returnByValue: true,
});
console.log('invoke', inv.result?.result?.value ?? JSON.stringify(inv.result));

let homePage;
for (let i = 0; i < 40; i++) {
  await delay(500);
  const pages = await listPages(port);
  const titles = pages.map((p) => p.title);
  console.log('pages', titles.join(' | '));
  homePage = pages.find((p) => /design-space-home/.test(p.url));
  if (homePage && pages.some((p) => /design-space-tabs/.test(p.url))) {
    console.log('home_tabs_open');
    break;
  }
}

if (homePage) {
  try {
    const home = connect(homePage.webSocketDebuggerUrl);
    await home.ready;
    await home.request('Page.enable');
    await home.request('Page.bringToFront');
    // Nudge BrowserWindow via CDP Target/Browser if available
    const info = await home.request('Target.getTargetInfo');
    const targetId = info.result?.targetInfo?.targetId;
    if (targetId) {
      const win = await home.request('Browser.getWindowForTarget', { targetId });
      const windowId = win.result?.windowId;
      if (windowId != null) {
        await home.request('Browser.setWindowBounds', {
          windowId,
          bounds: { windowState: 'normal' },
        });
        console.log('browser_window_normal', windowId);
      }
    }
    // Confirm Sign In chrome is present
    const ui = await home.request('Runtime.evaluate', {
      expression: `({
        body: (document.body?.innerText || '').slice(0, 300),
        hasSignIn: /Sign In/i.test(document.body?.innerText || ''),
      })`,
      returnByValue: true,
    });
    console.log('home_ui', JSON.stringify(ui.result?.result?.value));
    home.ws.close();
  } catch (e) {
    console.log('home_focus_err', String(e).slice(0, 200));
  }
}

await raiseCricutWindows();
session.ws.close();

if (!homePage) {
  console.log('advance_timeout');
  process.exit(1);
}

async function homeVisibleSignIn() {
  const pages = await listPages(port);
  const home = pages.find((p) => /design-space-home/.test(p.url));
  if (!home) return null;
  const homeSession = connect(home.webSocketDebuggerUrl);
  await homeSession.ready;
  const ui = await homeSession.request('Runtime.evaluate', {
    expression: `({
      hidden: document.hidden,
      vis: document.visibilityState,
      body: (document.body?.innerText || '').slice(0, 200),
      hasSignIn: /Sign In/i.test(document.body?.innerText || ''),
    })`,
    returnByValue: true,
  });
  homeSession.ws.close();
  return ui.result?.result?.value || null;
}

// Prefer natural visibility after UpdateComplete (proven on Wayland at 15:44 CT).
let visible = null;
for (let i = 0; i < 16; i++) {
  visible = await homeVisibleSignIn();
  console.log('natural_home_ui', i, JSON.stringify(visible));
  if (visible && !visible.hidden && visible.hasSignIn) break;
  await delay(400);
}

if (!(visible && !visible.hidden && visible.hasSignIn)) {
  if (process.env.CRICUT_INSPECT_PORT) {
    try {
      await showHomeHideAbout();
      await raiseCricutWindows();
      for (let i = 0; i < 10; i++) {
        visible = await homeVisibleSignIn();
        console.log('forced_home_ui', i, JSON.stringify(visible));
        if (visible && !visible.hidden && visible.hasSignIn) break;
        await delay(400);
      }
    } catch (e) {
      console.log('show_home_failed', String(e).slice(0, 240));
    }
  } else {
    console.log('natural_home_still_hidden_no_inspect');
  }
}

await raiseCricutWindows();

if (!(visible && !visible.hidden && visible.hasSignIn)) {
  // Still open Home/Tabs via CDP, but tell launcher the desktop may only show About splash.
  console.log('final_home_not_document_visible');
  process.exit(1);
}
console.log('final_home_visible_ok');
process.exit(0);
