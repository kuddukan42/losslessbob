#!/usr/bin/env node
/**
 * LosslessBob Visual-Verification Driver — the single screenshot engine.
 *
 * Two modes, one session-JSON action format (tools/debug_screens.json):
 *
 *   Electron mode (default) — Playwright `_electron.launch()` against the
 *   REAL built app (gui_next/out/main/index.js), on the display backend
 *   tools/electron_preflight.mjs already selected (Xvfb, recorded in
 *   tools/electron_driver.config.json `.selected`). Real window, real
 *   `window.api` preload bridge. PNGs → .debug/electron/.
 *   See archive/specs/FABLE_VISUAL_VERIFICATION.md §3, §6.
 *
 *   --renderer-only — headless Playwright Chromium against the Vite server
 *   (no Electron, no Xvfb; `window.api` stubbed). Seconds instead of an
 *   app boot; the fast path for renderer-content checks (absorbed from the
 *   retired tools/browser_driver.mjs, 2026-07-22). PNGs → .debug/.
 *
 * Electron mode does NOT re-probe display backends — it reads the committed
 * config and reuses the Xvfb lifecycle + socket-discovery helpers from
 * ./electron_display.mjs (shared with electron_preflight.mjs) and the
 * action-runner from ./driver_core.mjs.
 *
 * Usage:
 *   node tools/electron_driver.mjs [--renderer-only] [--no-build] [--keep]
 *                                  [--preview] [--no-server] <action> [args...]
 *
 * Actions:
 *   screenshot [file]              Save screenshot to the mode's debug dir
 *                                  (default: shot.png; absolute paths win)
 *   navigate <route> [file]        Navigate to hash route, then screenshot
 *   click <selector>               Click an element (CSS selector)
 *   fill <selector> <value>        Fill an input field
 *   eval <js>                      Evaluate JS expression, print result
 *   resize <w> <h> [file]          Resize the real window (renderer-only:
 *                                  the viewport), optional screenshot
 *   size-matrix [prefix]           Screenshot at 1280x768/1440x900/1920x1080/2560x1440
 *   scale-matrix [prefix] [route]  Relaunch at --force-device-scale-factor
 *                                  1/1.25/1.5/2, screenshot each (Electron
 *                                  mode only — needs a real app relaunch)
 *   watch <interval_ms> <max_ms> <prefix> [until-selector]
 *                                  Screenshot every interval_ms until the
 *                                  selector appears or max_ms elapses
 *   main-eval <js>                 Evaluate JS in the MAIN process (Electron
 *                                  mode only), print result
 *   session <json|path>            Run a JSON action sequence (array or {actions:[...]})
 *
 * Flags:
 *   --renderer-only  Fast path: headless Chromium vs the Vite server (see above)
 *   --no-build       Skip 'npm run build' in gui_next/ (assumes out/ is current)
 *   --keep           Keep the app/browser (and Xvfb) open after actions complete
 *   --preview        renderer-only: serve the built gui_next/out/renderer on a free
 *                    port instead of the in-process Vite dev server (port 5173, or a
 *                    free one if taken; serves source)
 *   --no-server      renderer-only: assume a server is already running (5173;
 *                    4173 with --preview)
 *
 * Session action types: screenshot, navigate, click, fill, type, clear,
 *   wait, wait-for, eval, hover, scroll-to, select, resize, size-matrix,
 *   watch, main-eval (see tools/driver_core.mjs). `scale-matrix` is CLI-only
 *   here — it needs a fresh app launch per scale, not a single session.
 *
 * Hard constraints honored in Electron mode (do not relax without updating
 * the spec):
 *   - LB_NO_BACKEND_SPAWN=1 is always set — the manually-started Flask
 *     backend on :5174 must survive a full driver session.
 *   - --disable-gpu and --no-sandbox always (from the selected config).
 *   - Screenshots only via Playwright page.screenshot() — no
 *     compositor/portal/VNC/grim/scrot.
 *   - ready-to-show never fires under Playwright (index.ts:146 gates
 *     win.show() on it) — this driver always forces show() via
 *     app.evaluate() after firstWindow().
 *   - Xvfb (and the Electron app) are killed on both the success and error
 *     paths — never left running behind a driver invocation.
 */

import { _electron, chromium } from 'playwright'
import { spawnSync } from 'child_process'
import { existsSync, readFileSync } from 'fs'
import { createServer as createHttpServer } from 'http'
import { connect, createServer as createNetServer } from 'net'
import { resolve, dirname, extname, join, sep } from 'path'
import { fileURLToPath } from 'url'
import { runActions, parseSessionArg, ensureDir } from './driver_core.mjs'
import { discoverX11Displays, pickFreeXvfbDisplay, startXvfb } from './electron_display.mjs'

const __filename = fileURLToPath(import.meta.url)
const __dirname  = dirname(__filename)
const ROOT       = resolve(__dirname, '..')
const GUI_DIR    = join(ROOT, 'gui_next')
// Electron mode gets its own output dir so a shared, mode-agnostic session
// file (tools/debug_screens.json) can't have Electron PNGs silently overwrite
// the Chromium ones — renderer-only keeps writing straight to .debug/
// (/verify depends on those paths). Covered by the existing `.debug/`
// .gitignore rule.
const DEBUG_DIR  = join(ROOT, '.debug', 'electron')
const RENDERER_DEBUG_DIR = join(ROOT, '.debug')
const MAIN_ENTRY = join(GUI_DIR, 'out/main/index.js')
const ELECTRON_BIN = join(GUI_DIR, 'node_modules/electron/dist/electron')
const CONFIG_PATH  = join(ROOT, 'tools/electron_driver.config.json')

const BACKEND_URL     = 'http://127.0.0.1:5174/api/status'
const LAUNCH_TIMEOUT_MS = 45000

// renderer-only mode: default ports, assumed with --no-server. --preview otherwise
// serves the build on any free port; dev mode falls back to one if 5173 is taken.
const DEV_PORT     = 5173
const PREVIEW_PORT = 4173
const BUILD_DIR    = join(GUI_DIR, 'out/renderer')
const MIME_TYPES   = {
  '.html': 'text/html; charset=utf-8',
  '.js': 'text/javascript; charset=utf-8',
  '.css': 'text/css; charset=utf-8',
  '.json': 'application/json',
  '.svg': 'image/svg+xml',
  '.png': 'image/png',
  '.jpg': 'image/jpeg',
  '.ico': 'image/x-icon',
  '.woff': 'font/woff',
  '.woff2': 'font/woff2',
}

// renderer-only mode: stub for window.api (the Electron preload bridge) —
// see gui_next/src/renderer/src/env.d.ts for the real shape.
// LB_DRIVER_FLASK_PORT points the stubbed renderer at a side backend (e.g. one
// on a DB copy) when 5174 is someone else's; Electron mode ignores it.
const SHIM_PORT = parseInt(process.env.LB_DRIVER_FLASK_PORT ?? '', 10) || 5174
// Written by the backend (backend/access_guard.py); a side backend on another app root
// sets LOSSLESSBOB_APP_ROOT.
function readApiToken() {
  try {
    return readFileSync(join(process.env.LOSSLESSBOB_APP_ROOT || ROOT, 'data/api_token'), 'utf8').trim()
  } catch {
    return ''
  }
}
const API_SHIM = `
  window.api = {
    flaskPort: ${SHIM_PORT},
    flaskBase: 'http://127.0.0.1:${SHIM_PORT}',
    apiToken: async () => ${JSON.stringify(readApiToken())},
    pickFolders: async () => [],
    pickDir: async () => null,
    pickFile: async () => null,
    openPath: async () => '',
    saveFile: async () => false,
    pickAndReadFile: async () => null,
    pickAndReadFiles: async () => [],
  }
`

// Logical (DIP) content box every scale-matrix row is pinned to before its
// screenshot, so each PNG lands at exactly SCALE_BASELINE * scale. Together
// with the largest size-matrix entry this drives the Xvfb screen geometry in
// electron_driver.config.json (`selected.xvfbScreen`) — the screen must fit
// 1440x900 at the max scale (2x => 2880x1800) plus window decoration, or the
// frame gets clamped and the row is a lie.
const SCALE_BASELINE = { w: 1440, h: 900 }

function log(...args) {
  process.stderr.write('[electron-driver] ' + args.join(' ') + '\n')
}

function ensureDebugDir() {
  ensureDir(DEBUG_DIR)
}

function build() {
  log("Building gui_next ('npm run build')...")
  const result = spawnSync('npm', ['run', 'build'], { cwd: GUI_DIR, stdio: 'inherit' })
  if (result.status !== 0) throw new Error(`Build failed (exit ${result.status})`)
  log('Build complete.')
}

function curlBackendStatus() {
  const result = spawnSync('curl', ['-s', '-m', '3', BACKEND_URL], { encoding: 'utf8' })
  return {
    exitCode: result.status,
    stdout: (result.stdout || '').trim(),
    ok: result.status === 0,
  }
}

function loadSelectedConfig() {
  if (!existsSync(CONFIG_PATH)) {
    throw new Error(
      `${CONFIG_PATH} not found — run tools/electron_preflight.mjs first (Bite 1).`,
    )
  }
  const config = JSON.parse(readFileSync(CONFIG_PATH, 'utf8'))
  if (!config.selected) {
    throw new Error(
      `${CONFIG_PATH} has no "selected" backend recorded — the preflight matrix ` +
      'has not been reviewed/decided yet (see FABLE_VISUAL_VERIFICATION.md §4/§7).',
    )
  }
  return config.selected
}

// ── renderer-only session (headless Chromium vs the Vite server) ────────────

async function waitForServer(url, maxMs = 15000, intervalMs = 200) {
  const deadline = Date.now() + maxMs
  while (Date.now() < deadline) {
    try {
      const res = await fetch(url, { signal: AbortSignal.timeout(intervalMs) })
      if (res.ok || res.status < 500) return true
    } catch { /* not ready yet */ }
    await new Promise(r => setTimeout(r, intervalMs))
  }
  return false
}

// Neither server here launches Electron: `npm run dev` and `npm run preview` are
// electron-vite commands that always open a real window, and preview's app also
// kills whatever holds :5174 and spawns its own backend (BUG-410).

/** True if something accepts connections on a loopback port (IPv4 or IPv6). */
async function portInUse(port) {
  const probes = ['127.0.0.1', '::1'].map(host => new Promise((done) => {
    const socket = connect({ port, host })
    socket.once('connect', () => { socket.destroy(); done(true) })
    socket.once('error', () => done(false))
  }))
  return (await Promise.all(probes)).some(Boolean)
}

/** A port the OS reports free. */
function freePort() {
  return new Promise((done, fail) => {
    const probe = createNetServer()
    probe.once('error', fail)
    probe.listen(0, '127.0.0.1', () => {
      const { port } = probe.address()
      probe.close(() => done(port))
    })
  })
}

/** Serve the built renderer (gui_next/out/renderer) on a free loopback port. */
async function startStaticServer() {
  if (!existsSync(join(BUILD_DIR, 'index.html'))) {
    throw new Error(`${BUILD_DIR} has no index.html — build gui_next first.`)
  }
  const server = createHttpServer((req, res) => {
    let file
    try {
      const { pathname } = new URL(req.url, 'http://localhost')
      file = join(BUILD_DIR, decodeURIComponent(pathname))
      if (pathname === '/') file = join(file, 'index.html')
      if (!file.startsWith(BUILD_DIR + sep)) throw new Error('outside the build dir')
      const body = readFileSync(file)
      res.writeHead(200, {
        'Content-Type': MIME_TYPES[extname(file)] ?? 'application/octet-stream',
      })
      res.end(body)
    } catch {
      res.writeHead(404).end('not found')
    }
  })
  await new Promise((done, fail) => {
    server.once('error', fail)
    server.listen(0, '127.0.0.1', done)
  })
  const url = `http://127.0.0.1:${server.address().port}`
  log(`Serving ${BUILD_DIR} at ${url}`)
  return {
    url,
    stop: () => new Promise((done) => {
      server.close(() => done())
      server.closeAllConnections()
    }),
  }
}

/** Run the renderer's Vite dev server in-process (electron.vite.config's renderer part). */
async function startViteServer() {
  const port = await portInUse(DEV_PORT) ? await freePort() : DEV_PORT
  log(`Starting the renderer Vite dev server on port ${port} (no Electron)...`)
  const { createServer } = await import(join(GUI_DIR, 'node_modules/vite/dist/node/index.js'))
  const { default: react } = await import(
    join(GUI_DIR, 'node_modules/@vitejs/plugin-react/dist/index.js'))
  const pkg = JSON.parse(readFileSync(join(GUI_DIR, 'package.json'), 'utf8'))
  const server = await createServer({
    configFile: false,
    root: join(GUI_DIR, 'src/renderer'),
    resolve: { alias: { '@renderer': join(GUI_DIR, 'src/renderer/src') } },
    define: { __APP_VERSION__: JSON.stringify(pkg.version) },
    plugins: [react()],
    server: { port, strictPort: true },
    logLevel: 'warn',
  })
  await server.listen()
  return { url: `http://localhost:${port}`, stop: () => server.close() }
}

async function runRendererSession(actions, opts) {
  const { preview, noServer, keepOpen } = opts

  let server = null
  if (!noServer) server = preview ? await startStaticServer() : await startViteServer()
  const baseUrl = server?.url ?? `http://localhost:${preview ? PREVIEW_PORT : DEV_PORT}`

  try {
    log(`Waiting for server at ${baseUrl}...`)
    if (!await waitForServer(baseUrl)) {
      throw new Error(`Server did not respond at ${baseUrl} within timeout.`)
    }
    return await driveRenderer(baseUrl, actions, keepOpen)
  } finally {
    if (server) await server.stop()
  }
}

async function driveRenderer(baseUrl, actions, keepOpen) {
  log('Launching headless Chromium...')
  const browser = await chromium.launch({ headless: true })
  // index.html's CSP pins connect-src to :5174, so a side-backend port needs CSP bypassed.
  const context = await browser.newContext({
    viewport: { width: 1440, height: 900 }, bypassCSP: SHIM_PORT !== 5174,
  })
  await context.addInitScript({ content: API_SHIM })
  const page = await context.newPage()

  log(`Navigating to ${baseUrl}...`)
  await page.goto(baseUrl)
  await page.waitForLoadState('domcontentloaded')


  // renderer-only capability set: resize maps to a Playwright viewport
  // resize (no real OS window here). No `mainEval` — there is no Electron
  // main process, so that action fails cleanly per-step in driver_core.
  const caps = {
    resize: async (w, h) => {
      await page.setViewportSize({ width: w, height: h })
    },
  }

  const results = await runActions(page, actions, { debugDir: RENDERER_DEBUG_DIR, log, caps })

  if (keepOpen) {
    log('--keep: browser left open. Ctrl+C to exit.')
    await new Promise(() => {}) // block forever
  }

  await browser.close()
  return results
}

// ── Electron launch + session ───────────────────────────────────────────────

async function runSession(actions, opts) {
  const { keepOpen, extraFlags = [] } = opts
  const selected = loadSelectedConfig()
  const launchFlags = [...selected.flags, ...extraFlags]
  log(`display backend: ${selected.name} (flags: ${launchFlags.join(' ')})`)

  if (!existsSync(MAIN_ENTRY)) {
    throw new Error(`Main entry not found: ${MAIN_ENTRY} — build gui_next first.`)
  }
  if (!existsSync(ELECTRON_BIN)) {
    throw new Error(`Electron binary not found: ${ELECTRON_BIN}`)
  }

  log('--- backend status before launch ---')
  const preStatus = curlBackendStatus()
  log(`GET ${BACKEND_URL} -> exit=${preStatus.exitCode} body=${preStatus.stdout.slice(0, 200)}`)

  const existingDisplays = discoverX11Displays()
  const displayNum = pickFreeXvfbDisplay(existingDisplays)
  const xvfbScreen = selected.xvfbScreen || '2560x1440x24'

  log(`starting Xvfb on :${displayNum} (screen ${xvfbScreen})...`)
  const xvfbProc = await startXvfb(displayNum, xvfbScreen)

  const env = { ...process.env }
  delete env.DISPLAY
  delete env.WAYLAND_DISPLAY
  Object.assign(env, selected.requiredEnv || { LB_NO_BACKEND_SPAWN: '1' })
  env.DISPLAY = `:${displayNum}`

  let app = null
  let results = []

  try {
    log('launching Electron...')
    app = await _electron.launch({
      executablePath: ELECTRON_BIN,
      args: [MAIN_ENTRY, ...launchFlags],
      cwd: GUI_DIR,
      env,
      timeout: LAUNCH_TIMEOUT_MS,
    })

    const page = await app.firstWindow({ timeout: LAUNCH_TIMEOUT_MS })
    log('firstWindow() resolved.')

    // ready-to-show never fires under Playwright's _electron.launch() (see
    // gui_next/src/main/index.ts:154 — win.on('ready-to-show', () => win.show())).
    // app.evaluate()'s callback has no `require` in scope; destructure BrowserWindow
    // off the callback's first argument instead of requiring 'electron' again.
    await app.evaluate(({ BrowserWindow }) => {
      const w = BrowserWindow.getAllWindows()[0]
      if (w) w.show()
    })
    log('forced window show() via app.evaluate().')

    await page.waitForTimeout(800) // let renderer settle/paint


    // Tier B capabilities for driver_core's shared action runner (§6):
    // real window resize and main-process eval, both only possible because
    // this tier drives the actual Electron app, not a bare Chromium tab.
    const caps = {
      resize: async (w, h) => {
        // DELIBERATE DEVIATION from spec §6 (which says setSize): we use
        // setContentSize. Tier A's resize is page.setViewportSize(), which
        // sets CONTENT size exactly; if Tier B sized the outer frame, the
        // same shared session file (tools/debug_screens.json) would produce
        // differently-sized PNGs per tier and a "2560x1440" screenshot
        // wouldn't actually be 2560x1440 (setSize gave 2559x1411 — the
        // title bar/borders eat the difference). Tier parity and honest
        // filenames beat the spec's literal wording. The app's minWidth/
        // minHeight (1280/768, gui_next/src/main/index.ts:141) are OUTER
        // constraints, so setContentSize(1280, 768) yields a larger outer
        // window and the minimum is still respected.
        //
        // app.evaluate()'s callback has no `require` in scope (finding 3,
        // §8 of the spec) — destructure BrowserWindow off the callback's
        // first argument instead of requiring 'electron' again, and pass
        // w/h as the second `evaluate()` argument rather than closing over
        // them (closures don't cross the IPC boundary to the main process).
        await app.evaluate(({ BrowserWindow }, size) => {
          const win = BrowserWindow.getAllWindows()[0]
          // setPosition is a Wayland no-op — never use it.
          if (win) win.setContentSize(size.w, size.h)
        }, { w, h })
      },
      mainEval: async (js) => {
        return app.evaluate((_electronModule, jsString) => {
          // eslint-disable-next-line no-eval
          return eval(jsString)
        }, js)
      },
    }

    ensureDebugDir()
    results = await runActions(page, actions, { debugDir: DEBUG_DIR, log, caps })

    if (keepOpen) {
      log('--keep: app left open. Ctrl+C to exit.')
      await new Promise(() => {}) // block forever
    }
  } finally {
    if (app) {
      try { await app.close() } catch { /* best effort */ }
    }
    try { xvfbProc.kill('SIGTERM') } catch { /* best effort */ }
  }

  log('--- backend status after run (must survive) ---')
  const postStatus = curlBackendStatus()
  log(`GET ${BACKEND_URL} -> exit=${postStatus.exitCode} body=${postStatus.stdout.slice(0, 200)}`)
  if (postStatus.exitCode !== 0 || !postStatus.stdout) {
    log('WARNING: backend on :5174 does not appear to be responding after the run.')
  }

  return results
}

// ── CLI ────────────────────────────────────────────────────────────────────

const argv         = process.argv.slice(2)
const noBuild      = argv.includes('--no-build')
const keep         = argv.includes('--keep')
const rendererOnly = argv.includes('--renderer-only')
const preview      = argv.includes('--preview')
const noServer     = argv.includes('--no-server')
const args         = argv.filter(a => !a.startsWith('--'))
const cmd          = args[0]

async function main() {
  if (!cmd) {
    process.stderr.write([
      'Usage: node tools/electron_driver.mjs [--renderer-only] [--no-build] [--keep]',
      '                                      [--preview] [--no-server] <action> [args]',
      '',
      'Actions:',
      '  screenshot [file]           Take screenshot (.debug/electron/<file>;',
      '                              --renderer-only: .debug/<file>)',
      '  navigate <route> [file]     Navigate to route + screenshot',
      '  click <selector>            Click element',
      '  fill <selector> <value>     Fill input',
      '  eval <js>                   Evaluate JS expression',
      '  resize <w> <h> [file]       Resize window (renderer-only: viewport)',
      '  size-matrix [prefix]        Screenshot at 1280x768/1440x900/1920x1080/2560x1440',
      '  scale-matrix [prefix] [route]',
      '                              Relaunch at scale 1/1.25/1.5/2, screenshot each',
      '                              (Electron mode only)',
      '  watch <interval_ms> <max_ms> <prefix> [until-selector]',
      '                              Screenshot every interval until selector/timeout',
      '  main-eval <js>              Evaluate JS in the main process (Electron mode only)',
      '  session <json|path>        Run a JSON action sequence',
      '',
      'Flags:',
      '  --renderer-only  Fast path: headless Chromium vs the Vite server (no Electron/Xvfb)',
      '  --no-build       Skip npm run build (assumes gui_next/out is current)',
      '  --keep           Leave the app/browser (and Xvfb) open after actions',
      '  --preview        renderer-only: serve the built renderer instead of the Vite dev server',
      '  --no-server      renderer-only: assume a server is already running (5173/4173)',
    ].join('\n') + '\n')
    process.exit(1)
  }

  if (rendererOnly && cmd === 'scale-matrix') {
    console.error('scale-matrix needs a real Electron relaunch per scale — not available with --renderer-only')
    process.exit(1)
  }

  // Electron mode runs the built app, so it builds unless told not to.
  // renderer-only dev mode serves source (no build needed); preview mode
  // serves the build, so it builds unless --no-build.
  if (rendererOnly ? (preview && !noBuild) : !noBuild) build()

  // scale-matrix needs a fresh app launch per scale (--force-device-scale-factor
  // is a launch flag, not something app.evaluate() can flip at runtime — see
  // §6/§8 of the spec), so it drives its own sequence of runSession() calls
  // instead of building one `actions` array for the generic path below.
  if (cmd === 'scale-matrix') {
    const prefix = args[1] ?? 'scale'
    const route  = args[2] ?? '/'
    const scales = [1, 1.25, 1.5, 2]
    const runs   = []
    try {
      for (const scale of scales) {
        log(`scale-matrix: relaunching at --force-device-scale-factor=${scale}`)
        const file = `${prefix}-${scale}x.png`
        const results = await runSession(
          [
            // Pin the logical baseline before shooting. Electron sizes are in
            // DIPs, so resizing to the same 1440x900 CONTENT box at every scale
            // makes each PNG come out at exactly 1440*scale x 900*scale — i.e.
            // the matrix means "same logical layout, varying DPR", which is the
            // point. Without this the run would inherit the default window's
            // 1440x872 content area and the rows wouldn't be comparable.
            { action: 'resize', w: SCALE_BASELINE.w, h: SCALE_BASELINE.h },
            { action: 'navigate', route },
            { action: 'screenshot', file },
          ],
          { keepOpen: false, extraFlags: [`--force-device-scale-factor=${scale}`] },
        )
        runs.push({ scale, results })
      }
      console.log(JSON.stringify(runs, null, 2))
      const anyFailed = runs.some(({ results }) => results.some(r => !r.ok))
      if (anyFailed) {
        process.stderr.write('\nscale-matrix: some action(s) failed.\n')
        process.exit(1)
      }
    } catch (err) {
      console.error(`Fatal: ${err.stack || err.message}`)
      process.exit(1)
    }
    return
  }

  let actions = []

  switch (cmd) {
    case 'screenshot':
      actions = [{ action: 'screenshot', file: args[1] ?? 'shot.png' }]
      break

    case 'navigate': {
      const route = args[1] ?? '/'
      const file  = args[2] ?? (route.replace(/^\//, '') || 'home') + '.png'
      actions = [
        { action: 'navigate', route },
        { action: 'screenshot', file },
      ]
      break
    }

    case 'click':
      if (!args[1]) { console.error('click requires a selector'); process.exit(1) }
      actions = [{ action: 'click', selector: args[1] }]
      break

    case 'fill':
      if (!args[1] || args[2] === undefined) {
        console.error('fill requires selector and value'); process.exit(1)
      }
      actions = [{ action: 'fill', selector: args[1], value: args[2] }]
      break

    case 'eval':
      if (!args[1]) { console.error('eval requires a JS expression'); process.exit(1) }
      actions = [{ action: 'eval', js: args[1] }]
      break

    case 'resize': {
      if (!args[1] || !args[2]) { console.error('resize requires w and h'); process.exit(1) }
      actions = [{
        action: 'resize', w: parseInt(args[1], 10), h: parseInt(args[2], 10), file: args[3],
      }]
      break
    }

    case 'size-matrix':
      actions = [{ action: 'size-matrix', prefix: args[1] ?? 'size' }]
      break

    case 'watch': {
      if (!args[1] || !args[2] || !args[3]) {
        console.error('watch requires interval_ms, max_ms, and prefix'); process.exit(1)
      }
      actions = [{
        action: 'watch',
        interval_ms: parseInt(args[1], 10),
        max_ms: parseInt(args[2], 10),
        prefix: args[3],
        until: args[4],
      }]
      break
    }

    case 'main-eval':
      if (!args[1]) { console.error('main-eval requires a JS expression'); process.exit(1) }
      actions = [{ action: 'main-eval', js: args[1] }]
      break

    case 'session': {
      if (!args[1]) { console.error('session requires JSON or a file path'); process.exit(1) }
      actions = parseSessionArg(args[1], existsSync, readFileSync)
      break
    }

    default:
      console.error(`Unknown action: ${cmd}`)
      process.exit(1)
  }

  try {
    const results = rendererOnly
      ? await runRendererSession(actions, { preview, noServer, keepOpen: keep })
      : await runSession(actions, { keepOpen: keep })
    console.log(JSON.stringify(results, null, 2))
    const failed = results.filter(r => !r.ok)
    if (failed.length) {
      process.stderr.write(`\n${failed.length} action(s) failed.\n`)
      process.exit(1)
    }
  } catch (err) {
    console.error(`Fatal: ${err.stack || err.message}`)
    process.exit(1)
  }
}

main().catch(err => { console.error(err); process.exit(1) })
