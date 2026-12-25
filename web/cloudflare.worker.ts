import type { RouteManifestNode } from './app/routes/handle.ts'
import fs from 'node:fs'
import path from 'node:path'
import process from 'node:process'
import { fileURLToPath } from 'node:url'
import { bindings, defineWorker } from 'cf/config'
import { extractRouteManifest } from './plugins/vite/route-manifest.ts'
import { loadServerEnvFiles } from './server/load-env.ts'

const PASSTHROUGH_ENV_KEYS = [
  'CONSOLE_API_URL',
  'SERVER_CONSOLE_API_URL',
  'INDEXING_MAX_SEGMENTATION_TOKENS_LENGTH',
  'TEXT_GENERATION_TIMEOUT_MS',
  'WEBAPP_ACCESS_PREFLIGHT_URL',
  'WORKFLOW_GENERATION_TIMEOUT_MS',
]

const projectRoot = fileURLToPath(new URL('.', import.meta.url))
const publicDir = fileURLToPath(new URL('./public', import.meta.url))

function collectTopLevelRouteSegments(
  nodes: readonly RouteManifestNode[],
  found: Set<string>,
): Set<string> {
  for (const node of nodes) {
    if (node.path && node.path !== '*') {
      const firstSegment = node.path.split('/')[0]
      if (firstSegment && !firstSegment.startsWith(':')) found.add(firstSegment)
    } else if (node.children) {
      collectTopLevelRouteSegments(node.children, found)
    }
  }
  return found
}

function listFiles(dir: string): string[] {
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const file = path.join(dir, entry.name)
    return entry.isDirectory() ? listFiles(file) : [file]
  })
}

function staticPublicRoutes(basePath: string) {
  if (basePath) return []
  const manifest = extractRouteManifest(projectRoot)
  const routeNames = collectTopLevelRouteSegments(
    manifest.routes,
    new Set<string>(manifest.serverRouteSegments),
  )
  return fs.readdirSync(publicDir, { withFileTypes: true }).flatMap((entry) => {
    if (!entry.isDirectory()) return [`!/${entry.name}`]
    if (!routeNames.has(entry.name)) return [`!/${entry.name}/*`]
    return listFiles(path.join(publicDir, entry.name)).map(
      (file) => `!/${path.relative(publicDir, file).split(path.sep).join('/')}`,
    )
  })
}

export function createWorker() {
  loadServerEnvFiles({ envDir: projectRoot })
  const textEnv = Object.fromEntries(
    Object.entries(process.env)
      .filter(
        ([key, value]) =>
          value !== undefined &&
          (key.startsWith('NEXT_PUBLIC_') || PASSTHROUGH_ENV_KEYS.includes(key)),
      )
      .map(([key, value]) => [key, bindings.text(value!)]),
  )

  const basePath = process.env.NEXT_PUBLIC_BASE_PATH || ''
  const publicRoutes = staticPublicRoutes(basePath)
  const placementRegion = process.env.CF_PLACEMENT_REGION

  return defineWorker({
    name: process.env.CF_WORKER_NAME || 'dify-web',
    entrypoint: './server/worker.ts',
    compatibilityDate: '2026-11-17',
    compatibilityFlags: ['nodejs_compat'],
    placement: placementRegion ? { region: placementRegion } : { mode: 'smart' },
    observability: { enabled: true },
    assets: {
      htmlHandling: 'none',
      notFoundHandling: 'none',
      runWorkerFirst: basePath ? ['/*'] : ['/*', '!/assets/*', ...publicRoutes],
    },
    env: {
      ASSETS: bindings.assets(),
      WEBAPP_ACCESS_PREFLIGHT_PROXY_SECRET: bindings.secret(),
      ...textEnv,
    },
  })
}
