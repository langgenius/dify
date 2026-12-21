import process from 'node:process'
import { serve } from '@hono/node-server'
import { loadServerEnvFiles } from './load-env'

async function startServer() {
  process.env.NODE_ENV ||= 'production'
  loadServerEnvFiles()

  const [{ env }, { createNodeWebApp }] = await Promise.all([import('@/env'), import('./node-app')])

  const app = createNodeWebApp()
  const port = Number(process.env.PORT || env.PORT || 3000)
  const hostname = process.env.HOSTNAME || '0.0.0.0'

  serve(
    {
      fetch: app.fetch,
      port,
      hostname,
    },
    (info) => {
      process.stdout.write(`Dify Web SPA server listening on http://${info.address}:${info.port}\n`)
    },
  )
}

void startServer()
