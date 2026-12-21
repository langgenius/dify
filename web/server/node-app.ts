import fs from 'node:fs'
import path from 'node:path'
import process from 'node:process'
import { fileURLToPath } from 'node:url'
import { serveStatic } from '@hono/node-server/serve-static'
import { Hono } from 'hono'
import { compress } from 'hono/compress'
import { env } from '@/env'
import { createWebServerApp } from './app'

export type NodeWebAppOptions = {
  clientDistDir?: string
  basePath?: string
}

export function resolveDefaultClientDistDir(currentDir: string, cwd = process.cwd()): string {
  const candidates = [
    path.resolve(currentDir, '../client'),
    path.resolve(currentDir, '../../client'),
    path.resolve(cwd, 'dist/client'),
  ]
  for (const candidate of candidates) {
    if (fs.existsSync(path.join(candidate, 'index.html'))) {
      return candidate
    }
  }
  return candidates[0]!
}

export function createNodeWebApp(options: NodeWebAppOptions = {}): Hono {
  const currentDir = path.dirname(fileURLToPath(import.meta.url))
  const clientDistDir = options.clientDistDir
    ? path.resolve(options.clientDistDir)
    : process.env.DIFY_WEB_CLIENT_DIR
      ? path.resolve(process.env.DIFY_WEB_CLIENT_DIR)
      : resolveDefaultClientDistDir(currentDir)
  const relativeClientRoot = path.relative(process.cwd(), clientDistDir) || '.'

  const indexHtmlPath = path.join(clientDistDir, 'index.html')
  if (!fs.existsSync(indexHtmlPath)) {
    throw new Error(`Built SPA index.html not found at ${indexHtmlPath}. Run 'pnpm build' first.`)
  }
  const indexHtmlTemplate = fs.readFileSync(indexHtmlPath, 'utf-8')

  const app = new Hono()
  const basePath = (options.basePath ?? env.NEXT_PUBLIC_BASE_PATH) || ''

  app.use('*', compress())

  const stripBasePath = (requestPath: string) => {
    if (!basePath) return requestPath
    if (requestPath === basePath) return '/'
    if (requestPath.startsWith(`${basePath}/`)) return requestPath.slice(basePath.length)
    return requestPath
  }

  const staticFiles = serveStatic({
    root: relativeClientRoot,
    rewriteRequestPath: stripBasePath,
  })

  // Serve hashed Vite bundles with immutable caching; return 404 (never immutable SPA HTML) when absent.
  app.use(`${basePath}/assets/*`, async (c) => {
    const response = await staticFiles(c, async () => {})
    if (response && response.status < 400) {
      if (response.status === 200) {
        const headers = new Headers(response.headers)
        headers.set('Cache-Control', 'public, max-age=31536000, immutable')
        return new Response(response.body, {
          status: response.status,
          headers,
        })
      }
      return response
    }
    return c.text('Not Found', 404, {
      'Cache-Control': 'no-store',
    })
  })

  // Serve public static files (excluding index.html, which requires runtime attribute injection).
  app.use('*', async (c, next) => {
    const cleanPath = stripBasePath(c.req.path)
    if (cleanPath === '/' || cleanPath === '/index.html' || !path.extname(cleanPath)) {
      return next()
    }
    return staticFiles(c, next)
  })

  const webApp = createWebServerApp({
    getIndexHtml: () => indexHtmlTemplate,
    basePath,
  })

  app.route('/', webApp)
  return app
}
