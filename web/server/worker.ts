import path from 'node:path'
import process from 'node:process'
import { env } from '@/env'
import { tryStripBasePath } from '@/utils/url-path'
import { createWebServerApp, finalizeImmutableAssetResponse } from './app'

export type WorkerEnv = Record<string, unknown> & {
  ASSETS?: {
    fetch: (request: Request | URL | string) => Promise<Response>
  }
}

function syncProcessEnvFromBindings(bindings: WorkerEnv) {
  for (const [key, value] of Object.entries(bindings)) {
    if (typeof value === 'string') process.env[key] = value
  }
}

function resolveConfiguredBasePath(workerEnv: WorkerEnv): string {
  const fromBinding =
    typeof workerEnv.NEXT_PUBLIC_BASE_PATH === 'string'
      ? workerEnv.NEXT_PUBLIC_BASE_PATH
      : undefined
  return (fromBinding ?? env.NEXT_PUBLIC_BASE_PATH ?? '').replace(/\/$/, '')
}

async function tryServeWorkerStaticAsset(
  request: Request,
  workerEnv: WorkerEnv,
  basePath: string,
): Promise<Response | null> {
  if (!workerEnv.ASSETS || (request.method !== 'GET' && request.method !== 'HEAD')) {
    return null
  }

  const url = new URL(request.url)
  const strippedPath = tryStripBasePath(url.pathname, basePath)
  if (!strippedPath) return null

  if (strippedPath.startsWith('/assets/')) {
    const assetUrl = new URL(`${strippedPath}${url.search}`, url.origin)
    const response = await workerEnv.ASSETS.fetch(new Request(assetUrl, request))
    return finalizeImmutableAssetResponse(response)
  }

  if (strippedPath === '/' || strippedPath === '/index.html' || !path.posix.extname(strippedPath)) {
    return null
  }

  const assetUrl = new URL(`${strippedPath}${url.search}`, url.origin)
  const response = await workerEnv.ASSETS.fetch(new Request(assetUrl, request))
  return response.status === 404 ? null : response
}

export default {
  async fetch(request: Request, workerEnv: WorkerEnv): Promise<Response> {
    syncProcessEnvFromBindings(workerEnv)
    const basePath = resolveConfiguredBasePath(workerEnv)

    const staticResponse = await tryServeWorkerStaticAsset(request, workerEnv, basePath)
    if (staticResponse) return staticResponse

    const app = createWebServerApp({
      getIndexHtml: async (req) => {
        if (!workerEnv.ASSETS) throw new Error('Missing ASSETS binding on Cloudflare Worker')
        const assetUrl = new URL('/index.html', req.url)
        const res = await workerEnv.ASSETS.fetch(new Request(assetUrl))
        if (!res.ok) throw new Error(`Failed to load /index.html from ASSETS (${res.status})`)
        return res.text()
      },
    })
    return app.fetch(request)
  },
}
