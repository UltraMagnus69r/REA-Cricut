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
  // Best-effort raise for XWayland Cricut windows. Never fail the advance.
  try {
    const { stdout } = await execFileAsync(
      'python3',
      [
        '-c',
        `
import shutil, subprocess
for cmd in (["wmctrl","-a","Cricut"], ["xdotool","search","--name","Cricut","windowactivate","%@"]):
    if shutil.which(cmd[0]):
        subprocess.run(cmd, check=False, timeout=2)
        print("raised_via", cmd[0])
try:
    from Xlib import X, display
    d = display.Display()
    root = d.screen().root
    net_client = d.intern_atom("_NET_CLIENT_LIST")
    net_name = d.intern_atom("_NET_WM_NAME")
    utf8 = d.intern_atom("UTF8_STRING")
    wm_name = d.intern_atom("WM_NAME")
    r = root.get_full_property(net_client, X.AnyPropertyType)
    if not r:
        raise SystemExit("no_client_list")
    for wid in r.value:
        w = d.create_resource_object("window", wid)
        try:
            p = w.get_full_property(net_name, utf8) or w.get_full_property(wm_name, X.AnyPropertyType)
            name = ""
            if p and p.value:
                name = p.value.decode("utf-8", "ignore") if isinstance(p.value, bytes) else str(p.value)
        except Exception:
            continue
        if "Cricut" not in name and "Design Space" not in name:
            continue
        try:
            w.map()
            w.configure(stack_mode=X.Above)
            w.set_input_focus(X.RevertToParent, X.CurrentTime)
            d.sync()
            print("xlib_raised", name)
        except Exception as ex:
            print("xlib_fail", name, ex)
except Exception as ex:
    print("xlib_unavailable", type(ex).__name__, ex)
`,
      ],
      { timeout: 5000 },
    );
    console.log('raise', (stdout || '').trim());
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
process.exit(0);
