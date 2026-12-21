import process from 'node:process'
import { createWebServerApp } from './app'

type WorkerEnv = Record<string, unknown> & {
  ASSETS?: {
    fetch: (request: Request | URL | string) => Promise<Response>
  }
}

function syncProcessEnvFromBindings(bindings: WorkerEnv) {
  for (const [key, value] of Object.entries(bindings)) {
    if (typeof value === 'string') process.env[key] = value
  }
}

export default {
  async fetch(request: Request, workerEnv: WorkerEnv): Promise<Response> {
    syncProcessEnvFromBindings(workerEnv)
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
