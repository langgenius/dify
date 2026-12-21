import fs from 'node:fs'
import path from 'node:path'
import process from 'node:process'
import { fileURLToPath } from 'node:url'
import { serve } from '@hono/node-server'
import { serveStatic } from '@hono/node-server/serve-static'
import { Hono } from 'hono'
import { env } from '@/env'
import { createWebServerApp } from './app'

const currentDir = path.dirname(fileURLToPath(import.meta.url))
const clientDistDir = process.env.DIFY_WEB_CLIENT_DIR
  ? path.resolve(process.env.DIFY_WEB_CLIENT_DIR)
  : path.resolve(currentDir, '../client')
const relativeClientRoot = path.relative(process.cwd(), clientDistDir) || '.'

const indexHtmlPath = path.join(clientDistDir, 'index.html')
if (!fs.existsSync(indexHtmlPath)) {
  throw new Error(`Built SPA index.html not found at ${indexHtmlPath}. Run 'pnpm build' first.`)
}
const indexHtmlTemplate = fs.readFileSync(indexHtmlPath, 'utf-8')

const app = new Hono()
const basePath = env.NEXT_PUBLIC_BASE_PATH || ''

const stripBasePath = (requestPath: string) => {
  if (!basePath) return requestPath
  if (requestPath === basePath) return '/'
  if (requestPath.startsWith(`${basePath}/`)) return requestPath.slice(basePath.length)
  return requestPath
}

// Serve hashed Vite bundles with immutable caching.
app.use(
  `${basePath}/assets/*`,
  async (c, next) => {
    await next()
    if (c.res.status === 200) {
      c.res.headers.set('Cache-Control', 'public, max-age=31536000, immutable')
    }
  },
  serveStatic({
    root: relativeClientRoot,
    rewriteRequestPath: stripBasePath,
  }),
)

// Serve public static files (excluding index.html, which requires runtime attribute injection).
app.use('*', async (c, next) => {
  const cleanPath = stripBasePath(c.req.path)
  if (cleanPath === '/' || cleanPath === '/index.html' || !path.extname(cleanPath)) {
    return next()
  }
  return serveStatic({
    root: relativeClientRoot,
    rewriteRequestPath: stripBasePath,
  })(c, next)
})

const webApp = createWebServerApp({
  getIndexHtml: () => indexHtmlTemplate,
})

app.route('/', webApp)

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
