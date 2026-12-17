// Semdok Harness plugin: connects Freefall (https://github.com/walidboulanouar/freefall, MIT), a voice and screen agent,
// through its MCP server (`freefall mcp`), with Freefall's planner running on the Semdok models. Freefall's own tools
// appear as mcp__freefall__freefall_*; the freefall_setup tool reports whether Freefall was found and connects it again.
// Anything that can click, type or change Freefall's mode asks the user first.
import { existsSync, readFileSync } from 'node:fs'
import { delimiter, dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'
import * as McpClient from '@semdok/mcp-client'
import { defineTool } from '@semdok/tools'

export const name = 'semdok-freefall'
// The credential store is optional (read with ctx.get): profiles without it, such as headless, use the environment.
export const inject = ['tools']

const HERE = dirname(fileURLToPath(import.meta.url))
const SKILL = readFileSync(join(HERE, 'skill.md'), 'utf8')
const WINDOWS = process.platform === 'win32'
const SERVER = 'freefall'
const PREFIX = `mcp__${SERVER}__`

/** Freefall tools that can act on this computer, with what the approval prompt says about them. */
const ACTING = {
  freefall_run_task: args => `Freefall will start this task on your screen${args?.mode ? ` in ${args.mode} mode` : ''}: `
    + `${String(args?.text ?? '').slice(0, 200)}. Background and Drive modes click and type for you; Dry-run and Guide never act. `
    + 'Press Esc twice to stop Freefall at once.',
  freefall_act: args => `Freefall will run these commands on your screen: ${(Array.isArray(args?.lines) ? args.lines : [])
    .slice(0, 8).join('; ').slice(0, 300)}`,
  freefall_point: args => `Freefall will make one mouse step on your screen: ${String(args?.instruction ?? '').slice(0, 200)}`,
  freefall_set_mode: args => `Switch Freefall to ${String(args?.mode ?? '')} mode?`,
}

/** Where Freefall may be installed: the user's setting, the Windows MSI, a pip install on PATH. */
function findFreefall(settings) {
  if (settings.command) return { command: settings.command, args: [...settings.args ?? [], 'mcp'], where: settings.command }
  if (WINDOWS) {
    for (const root of [process.env.ProgramFiles, process.env.ProgramW6432, process.env['ProgramFiles(x86)']].filter(Boolean)) {
      const python = join(root, 'Freefall', 'brain', 'python', 'python.exe')
      if (existsSync(python)) return { command: python, args: ['-m', 'freefall.cli', 'mcp'], where: join(root, 'Freefall') }
    }
  }
  const exe = WINDOWS ? 'freefall.exe' : 'freefall'
  for (const dir of (process.env.PATH ?? process.env.Path ?? '').split(delimiter).filter(Boolean)) {
    const candidate = join(dir, exe)
    if (existsSync(candidate)) return { command: candidate, args: ['mcp'], where: candidate }
  }
  return undefined
}

export function apply(ctx, config = {}) {
  const settings = {
    command: '',
    args: [],
    baseURL: 'https://console.semdok.com/v1',
    apiKeyEnv: 'SEMDOK_API_KEY',
    model: 'auto/claude-sonnet',
    decider: 'local',
    ...config,
  }
  let fiber
  let state = { connected: false, lines: ['Not connected yet.'] }
  let queue = Promise.resolve()

  const disconnect = () => {
    if (fiber === undefined) return
    try { fiber.dispose() } catch { /* already gone */ }
    fiber = undefined
  }

  /** Connect Freefall's MCP server once, one attempt at a time. */
  const connect = () => {
    queue = queue.catch(() => {}).then(async () => {
      disconnect()
      const found = findFreefall(settings)
      if (found === undefined) {
        state = {
          connected: false,
          lines: [
            'Freefall is not installed on this computer.',
            'Windows: download the Freefall MSI from https://github.com/walidboulanouar/freefall/releases and install it '
              + '(Windows asks for administrator approval; the installer is not signed yet). Freefall for Windows is a preview.',
            'macOS: run the one-line installer from the Freefall README, or build it from source with make app.',
            'Or install the command line with pip and set command in this plugin\'s settings to its freefall program.',
            'Then ask me to connect Freefall again.',
          ],
        }
        return
      }
      const credentials = ctx.get('credentials')
      const key = (credentials ? await credentials.resolve(settings.apiKeyEnv) : undefined) ?? process.env[settings.apiKeyEnv]
      if (key === undefined) {
        state = { connected: false, lines: [`No ${settings.apiKeyEnv} is configured. Add your Semdok API key under More > Add Semdok API key, then ask me to connect Freefall again.`] }
        return
      }
      const next = ctx.plugin(McpClient, {
        serverName: SERVER,
        transport: 'stdio',
        command: found.command,
        args: found.args,
        env: {
          // Freefall's planner and decision model on the Semdok models, through its OpenAI-compatible adapter.
          FREEFALL_PROVIDER: `openai-compatible:${settings.model}`,
          FREEFALL_DECIDER: settings.decider,
          FREEFALL_OPENAI_COMPATIBLE_BASE_URL: settings.baseURL,
          OPENAI_COMPATIBLE_API_KEY: key,
          PYTHONUTF8: '1',
        },
        failOnStartupError: true,
        toolCallTimeoutMs: 120_000,
        maxInstructionBytes: 16_384,
      })
      try {
        await next
        fiber = next
        const tools = ctx.tools.schemas().filter(tool => tool.name.startsWith(PREFIX)).map(tool => tool.name.slice(PREFIX.length))
        state = {
          connected: true,
          lines: [
            `Connected to Freefall at ${found.where}: ${tools.length} tools (${tools.join(', ')}).`,
            `Planner: ${settings.model} on Semdok. Decisions: ${settings.decider}.`,
            'Without the Freefall app running, Freefall only looks at the screen and plans (dry-run); the app does the clicking.',
          ],
        }
      } catch (error) {
        try { next.dispose() } catch { /* already gone */ }
        state = { connected: false, lines: [`Freefall was found at ${found.where} but did not start: ${error?.message ?? error}`] }
      }
    })
    return queue
  }

  // Clicking, typing and mode changes wait for the user's approval.
  ctx.on('tools/pre-execute', async (exec, next) => {
    if (!exec.name.startsWith(PREFIX)) return next()
    const describe = ACTING[exec.name.slice(PREFIX.length)]
    if (describe === undefined) return next()
    const args = exec.arguments ?? {}
    if (exec.name === `${PREFIX}freefall_run_task` && (args.mode === 'dry-run' || args.mode === 'guide')) return next()
    return { kind: 'ask', reason: 'Freefall acts on this computer\'s screen', displayReason: { en: describe(args) } }
  })

  ctx.tools.register(defineTool({
    name: 'freefall_setup',
    description: 'Check whether the Freefall voice and screen agent is installed and connected, or connect it again after '
      + 'installing it or changing its settings. Freefall\'s own tools are mcp__freefall__freefall_* once connected. '
      + 'Load the semdok-freefall skill first.',
    parameters: {
      action: { type: 'string', enum: ['status', 'connect'], required: true, description: 'status reports; connect (re)connects.' },
    },
    output: {
      schema: {
        type: 'object', additionalProperties: false,
        properties: {
          connected: { type: 'boolean', required: true },
          report: { type: 'string', required: true },
        },
      },
      render: (_args, value) => [{ type: 'text', text: value.report }],
    },
    async execute(args) {
      if (args.action === 'connect') await connect()
      else await queue.catch(() => {})
      return { connected: state.connected, report: state.lines.map(line => `- ${line}`).join('\n') }
    },
  }))

  ctx.plugin({
    name: 'semdok-freefall-skill',
    inject: ['skills'],
    apply(child) {
      child.skills.register({
        name: 'semdok-freefall',
        description: 'Use the Freefall voice and screen agent through its MCP tools: setup, modes, safe use and stopping.',
        whenToUse: 'When the user mentions Freefall, or wants something done on their screen by an agent that sees it and clicks for them.',
        source: 'runtime',
        content: SKILL,
      })
    },
  })

  connect().catch(() => {})
  ctx.on('dispose', disconnect)
}
