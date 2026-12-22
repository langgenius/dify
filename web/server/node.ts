import path from 'node:path'
import process from 'node:process'
import { serve } from '@hono/node-server'
import { loadServerEnvFiles } from './load-env'

async function startServer() {
  process.env.NODE_ENV ||= 'production'
  loadServerEnvFiles()

  const [{ env }, { createNodeWebApp }] = await Promise.all([import('@/env'), import('./node-app')])

  // This file is built to `dist/server/index.mjs`.
  const app = createNodeWebApp({
    clientDistDir: path.resolve(import.meta.dirname, '../client'),
  })
  const port = Number(process.env.PORT || env.PORT || 3000)
  const hostname = process.env.HOSTNAME || '0.0.0.0'

  const server = serve(
    {
      fetch: app.fetch,
      port,
      hostname,
    },
    (info) => {
      process.stdout.write(`Dify Web SPA server listening on http://${info.address}:${info.port}\n`)
    },
  )

  // Node runs as PID 1 in the container, where an unhandled SIGTERM is ignored.
  for (const signal of ['SIGTERM', 'SIGINT'] as const)
    process.once(signal, () => server.close(() => process.exit(0)))
}

void startServer()
