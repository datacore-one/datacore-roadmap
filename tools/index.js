// roadmap — MCP Tool Definitions
//
// Mirrors the structure used by the ventures module. Plain JS (ESM) for
// direct dynamic import by the datacore-mcp server.
// Invokes `lib/roadmap_api.py --stdin-json` using the installed Datacore Python.

import { z, findPython } from '@datacore-one/mcp/runtime'
import { execFile } from 'node:child_process'
import * as path from 'node:path'
import { fileURLToPath } from 'node:url'

const apiScript = fileURLToPath(new URL('../lib/roadmap_api.py', import.meta.url))

async function runRoadmapApi(action, args, ctx) {
  const python = findPython()
  if (!python) throw new Error('Compatible installed Python is unavailable; reconcile DATACORE_PYTHON')
  if (!ctx?.storage?.basePath || !path.isAbsolute(ctx.storage.basePath)) {
    throw new Error('Roadmap data scope is unavailable')
  }

  const env = { LANG: 'C.UTF-8', TZ: 'UTC' }
  for (const name of ['HOME', 'PATH', 'DATACORE_LIB', 'DATACORE_ROOT', 'ROADMAP_SPACE']) {
    if (process.env[name] !== undefined) env[name] = process.env[name]
  }

  const input = JSON.stringify({ ...args, action, root: ctx.storage.basePath })
  if (Buffer.byteLength(input) > 16384) throw new Error('request too large')

  const raw = await new Promise((resolve, reject) => {
    const child = execFile(
      python,
      ['-I', '-B', apiScript, '--stdin-json'],
      {
        encoding: 'utf8',
        env,
        timeout: 30000,
        maxBuffer: 4 * 1024 ** 2,
        killSignal: 'SIGKILL',
      },
      (error, stdout, stderr) => {
        if (error) {
          const detail = (stderr || error.message || '').trim()
          reject(new Error(detail || 'roadmap_api invocation failed'))
        } else {
          resolve(stdout)
        }
      },
    )
    child.stdin.once('error', (err) => {
      child.kill('SIGKILL')
      reject(err)
    })
    child.stdin.end(input)
  })

  const response = JSON.parse(raw)
  if (response?.version !== 1 || !response.result || typeof response.result !== 'object' || Array.isArray(response.result)) {
    throw new Error('Invalid roadmap_api response')
  }
  return response.result
}

// --- Tools ---

export const tools = [
  {
    name: 'roadmap_summary',
    description: 'Summarize a space roadmap: north star, goals, milestones, counts by horizon/status/track, now items, blocked items, and optional markdown view.',
    inputSchema: z.object({
      space: z.string().describe('Target space directory under Data root (e.g. "1-example", "2-project")'),
      track: z.string().optional().describe('Optional track name filter'),
      horizon: z.enum(['now', 'next', 'later', 'gated']).optional().describe('Optional horizon filter'),
      include_markdown: z.boolean().optional().describe('Include rendered markdown roadmap view (default: false)'),
    }),
    handler: async (args, ctx) => runRoadmapApi('roadmap_summary', args, ctx),
  },

  {
    name: 'roadmap_validate',
    description: 'Validate a space roadmap.yaml against org/intents.org, check intent coverage, and optionally query items by field=value.',
    inputSchema: z.object({
      space: z.string().describe('Target space directory under Data root'),
      file: z.string().optional().describe('Optional alternate roadmap YAML path within the space'),
      query: z.string().optional().describe('Optional field=value filter (e.g. "blocked_on=human", "horizon=now")'),
      include_coverage: z.boolean().optional().describe('Include intent coverage report (default: true)'),
    }),
    handler: async (args, ctx) => runRoadmapApi('roadmap_validate', args, ctx),
  },

  {
    name: 'roadmap_drift',
    description: 'Reconcile roadmap.yaml claims against open org tasks, stale note dates, stray roadmap markdown files, and optionally GitHub issues.',
    inputSchema: z.object({
      space: z.string().describe('Target space directory under Data root'),
      check_github: z.boolean().optional().describe('Also verify linked GitHub issue states via gh CLI (default: false)'),
      stale_days: z.number().int().positive().optional().describe('Age threshold in days for stale-note warnings (default: 45)'),
    }),
    handler: async (args, ctx) => runRoadmapApi('roadmap_drift', args, ctx),
  },

  {
    name: 'intent_graph',
    description: 'Inspect a space intent graph: hierarchy, high-leverage nodes, frontier gaps, spotlight alignment, outline, and optional open task placement.',
    inputSchema: z.object({
      space: z.string().describe('Target space directory under Data root'),
      include_tasks: z.boolean().optional().describe('Annotate nodes with open task placement counts (default: false)'),
      include_outline: z.boolean().optional().describe('Include nested markdown outline (default: true)'),
    }),
    handler: async (args, ctx) => runRoadmapApi('intent_graph', args, ctx),
  },

  {
    name: 'sprint_status',
    description: 'Discover sprints in a space, classify running vs expired, validate against sprint schema, and report drift/health problems.',
    inputSchema: z.object({
      space: z.string().describe('Target space directory under Data root'),
      fetch: z.boolean().optional().describe('Fetch remote integration branches before reading code-repo sprints (default: false)'),
      check_prs: z.boolean().optional().describe('Verify in-flight PR merge states via gh CLI (default: false)'),
      validate: z.boolean().optional().describe('Validate each sprint against sprint.schema.json and closed-sprint rules (default: true)'),
    }),
    handler: async (args, ctx) => runRoadmapApi('sprint_status', args, ctx),
  },

  {
    name: 'sprint_sync',
    description: 'Project active or named sprint agent items into org/next_actions.org and org/nightshift.org. Dry-run by default; pass apply=true to write.',
    inputSchema: z.object({
      space: z.string().describe('Target space directory under Data root'),
      sprint: z.string().optional().describe('Specific sprint ID or path fragment to sync'),
      active: z.boolean().optional().describe('Select active non-expired sprints when sprint is omitted (default: true)'),
      stretch: z.boolean().optional().describe('Include stretch items in addition to backlog (default: false)'),
      apply: z.boolean().optional().describe('Write changes to org files and nightshift.org (default: false — dry run)'),
      fetch: z.boolean().optional().describe('Fetch remote integration branches before discovery (default: false)'),
      check_prs: z.boolean().optional().describe('Skip in-flight items whose linked PR has already merged (default: false)'),
    }),
    handler: async (args, ctx) => runRoadmapApi('sprint_sync', args, ctx),
  },

  {
    name: 'canvas_list',
    description: 'Discover project canvases (CANVAS.md), sprint canvases (sprints/*/canvas.md), and structured org/projects.org entries for a space.',
    inputSchema: z.object({
      space: z.string().describe('Target space directory under Data root'),
      include_projects_org: z.boolean().optional().describe('Include open/closed project outcomes from org/projects.org (default: true)'),
    }),
    handler: async (args, ctx) => runRoadmapApi('canvas_list', args, ctx),
  },
]
