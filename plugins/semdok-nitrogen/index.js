/** Semdok browser game tool. Each run owns a temporary browser profile. */
import { spawn } from 'node:child_process'
import { existsSync, mkdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { defineTool } from '@semdok/tools'
import { resolveDshHome } from '@semdok/home-paths'

export const name = 'semdok-nitrogen'
export const inject = ['tools']
const script = fileURLToPath(new URL('./runner.py', import.meta.url))
const requirements = fileURLToPath(new URL('./requirements.txt', import.meta.url))
const WINDOWS = process.platform === 'win32'

/** A Python 3.11+ to build the plugin's environment with: the one Semdok Harness ships, else the system's. */
function basePython(home) {
  const exe = WINDOWS ? 'python.exe' : join('bin', 'python3')
  const candidates = [
    join(home, 'dsh-runtimes', 'dsh-primary-runtime', 'dependencies', 'python', exe),
    ...[process.resourcesPath, process.env.SEMDOK_HARNESS_APP_DIR]
      .filter(Boolean).map(root => join(root, 'runtime', 'primary-runtime', 'dependencies', 'python', exe)),
  ]
  return candidates.find(path => existsSync(path)) ?? (WINDOWS ? 'python' : 'python3')
}

/** Run one setup command; reject with the tail of its output. */
function run(command, args, signal) {
  return new Promise((resolve, reject) => {
    const child = spawn(command, args, { windowsHide: true, env: { ...process.env, PYTHONUTF8: '1', PIP_DISABLE_PIP_VERSION_CHECK: '1' } })
    let tail = ''
    const keep = chunk => { tail = (tail + chunk).slice(-2000) }
    child.stdout.setEncoding('utf8').on('data', keep)
    child.stderr.setEncoding('utf8').on('data', keep)
    const abort = () => child.kill()
    signal?.addEventListener('abort', abort, { once: true })
    child.once('error', (error) => { signal?.removeEventListener('abort', abort); reject(error) })
    child.once('close', (code) => {
      signal?.removeEventListener('abort', abort)
      if (signal?.aborted) reject(signal.reason ?? new Error('setup was stopped'))
      else if (code === 0) resolve()
      else reject(new Error(`${command} ${args.slice(0, 3).join(' ')} failed (exit ${code}):\n${tail.trim()}`))
    })
  })
}

/**
 * The plugin's own Python with Playwright and Pillow, created once under plugin-data. Playwright drives the browser
 * already on this computer, so no browser is downloaded.
 */
async function ensureEnvironment(dir, signal, progress) {
  const python = WINDOWS ? join(dir, 'py', 'Scripts', 'python.exe') : join(dir, 'py', 'bin', 'python')
  const stamp = join(dir, 'installed.txt')
  const wanted = readFileSync(requirements, 'utf8').trim()
  if (existsSync(python) && existsSync(stamp) && readFileSync(stamp, 'utf8').trim() === wanted) return python
  mkdirSync(dir, { recursive: true })
  progress?.('Setting up the game runner (Playwright and Pillow, about 60 MB, first time only)')
  rmSync(join(dir, 'py'), { recursive: true, force: true })
  rmSync(stamp, { force: true })
  await run(basePython(resolveDshHome()), ['-m', 'venv', join(dir, 'py')], signal)
  await run(python, ['-m', 'pip', 'install', '--disable-pip-version-check', '-r', requirements], signal)
  await run(python, ['-c', 'import playwright.sync_api, PIL'], signal)
  writeFileSync(stamp, wanted)
  return python
}

function play(python, request, config, exec) {
  return new Promise((resolve, reject) => {
    const env = Object.fromEntries(Object.entries(process.env).filter(([key]) =>
      /^(path|pathext|systemroot|windir|temp|tmp|userprofile|localappdata|appdata|programfiles(?:\(x86\))?|home|systemdrive|comspec|semdok_nitrogen_token)$/i.test(key)))
    const child = spawn(python, ['-u', script], { windowsHide: true, env })
    let output = '', error = '', timer
    const stop = () => {
      child.stdin.end()
      timer ??= setTimeout(() => child.kill(), 3000)
    }
    child.stdout.setEncoding('utf8').on('data', chunk => { output = (output + chunk).slice(-4096) })
    child.stderr.setEncoding('utf8').on('data', chunk => { error = (error + chunk).slice(-1200) })
    child.on('error', reject)
    child.stdin.on('error', err => { error = err.message })
    child.once('close', code => {
      clearTimeout(timer)
      exec.signal.removeEventListener('abort', stop)
      if (exec.signal.aborted) return reject(exec.signal.reason)
      if (code !== 0) return reject(new Error(error.trim() || 'Browser runner exited early. Check Python and Playwright.'))
      try { resolve(JSON.parse(output)) } catch (err) { reject(err) }
    })
    child.stdin.write(JSON.stringify(request) + '\n')
    exec.signal.addEventListener('abort', stop, { once: true })
    if (exec.signal.aborted) stop()
  })
}

/** Register one approval-gated browser game tool.
 * @param ctx - Semdok plugin context.
 * @param config - Deployment settings for browser, Python and time limits.
 */
export function apply(ctx, config) {
  const { maxSeconds, readySeconds, browser } = config
  if (![maxSeconds, readySeconds].every(n => Number.isInteger(n) && n > 0 && n <= 3600)
    || !['msedge','chrome','chromium'].includes(browser) || typeof (config.python ?? '') !== 'string') throw new Error('Invalid game runner configuration')
  const dataDir = join(resolveDshHome(), 'plugin-data', 'semdok-nitrogen')
  let preparing
  /** The Python to run games with: the configured one, else the plugin's own environment. */
  const pythonFor = (exec) => {
    if (config.python) return Promise.resolve(config.python)
    preparing ??= ensureEnvironment(dataDir, exec.signal, text => exec.progress?.(text))
      .catch((error) => { preparing = undefined; throw error })
    return preparing
  }
  let busy = false
  ctx.on('tools/pre-execute', async (exec, next) => {
    if (exec.name !== 'browser_game_play') return next()
    const args = exec.arguments ?? {}
    const target = args.mode === 'polytrack' ? 'PolyTrack Summer 1 on www.kodub.com' : args.url || 'local practice game'
    return { kind: 'ask', reason: 'Open a game and send game keys',
      displayReason: { en: 'Open ' + target + ' for up to ' + (args.seconds ?? 30) + ' seconds of play? '
        + (args.mode === 'nitrogen' ? 'Canvas frames go to your configured NitroGen bridge. ' : 'Frames stay local. ')
        + (args.mode === 'polytrack' ? 'Driving starts automatically. Cancel the tool to stop.' : 'Click the canvas and press F8 to begin. Escape stops play.') } }
  })
  ctx.tools.register(defineTool({
    name: 'browser_game_play',
    description: 'Play an authorized browser canvas game in a separate window. Use practice for the offline demo, track for a horizontal catcher with two hex colors (same color for a bottom paddle and ball), or nitrogen for the configured GPU bridge. Only start on explicit user request. No logins, purchases or competitive matches. Report run statistics without claiming victory.',
    timeoutMs: (maxSeconds + readySeconds + 60) * 1000,
    parameters: {
      mode: { type: 'string', enum: ['practice','track','nitrogen','polytrack'], required: true, description: 'Use polytrack for automatic solo driving on Summer 1 at Kodub. Omit the URL.' },
      url: { type: 'string', description: 'User supplied HTTPS game page. Omit for practice.' },
      seconds: { type: 'number', description: 'Play duration in whole seconds, default 30.' },
      layout: { type: 'string', enum: ['arrows','wasd'], description: 'Movement keys. Default arrows.' },
      player: { type: 'string', description: 'Player color #RRGGBB for track mode.' },
      target: { type: 'string', description: 'Collectible color #RRGGBB for track mode.' },
    },
    output: {
      schema: { type: 'object', additionalProperties: false, properties: {
        status: { type: 'string', required: true }, frames: { type: 'number', required: true },
        presses: { type: 'number', required: true }, score: { type: 'number', required: true },
      } },
      render: (_, v) => [{ type: 'text', text: v.status + ' · ' + v.frames + ' frames · ' + v.presses + ' key presses'
        + (v.score >= 0 ? ' · ' + v.score + ' catches' : '') }],
    },
    async execute(args, exec) {
      if (busy) throw new Error('A browser game is already running.')
      const seconds = args.seconds ?? 30
      if (!Number.isInteger(seconds) || seconds < 1 || seconds > maxSeconds) throw new Error('Choose 1 to ' + maxSeconds + ' seconds.')
      if (args.mode === 'practice' && args.url) throw new Error('Practice uses the included game only.')
      if (args.mode === 'polytrack' && args.url) throw new Error('PolyTrack uses the official Kodub page.')
      if (args.mode !== 'practice' && args.mode !== 'polytrack') {
        const url = new URL(args.url)
        if (url.protocol !== 'https:' || url.username || url.password) throw new Error('Use an HTTPS game URL without credentials.')
      }
      busy = true
      try {
        const python = await pythonFor(exec)
        exec.progress?.(args.mode === 'polytrack' ? 'Driving Summer 1 on Kodub' : args.mode === 'practice' ? 'Starting practice' : 'Click the game canvas, then press F8. Escape stops play.')
        return await play(python, { ...args, seconds, browser, readySeconds, companion: config.companion }, config, exec)
      } finally { busy = false }
    },
  }))
}
