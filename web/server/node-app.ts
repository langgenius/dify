import fs from 'node:fs'
import path from 'node:path'
import process from 'node:process'
import { fileURLToPath } from 'node:url'
import { serveStatic } from '@hono/node-server/serve-static'
import { Hono } from 'hono'
import { compress } from 'hono/compress'
import { env } from '@/env'
import { stripBasePath } from '@/utils/url-path'
import { createWebServerApp, finalizeImmutableAssetResponse } from './app'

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

/** Public files keep their name across releases, so browsers must revalidate them. */
function withRevalidation(request: Request, response: Response): Response {
  if (response.status !== 200) return response

  const size = response.headers.get('Content-Length')
  const modifiedAt = Date.parse(response.headers.get('Last-Modified') ?? '')
  const etag = `"${size}-${modifiedAt}"`
  const headers = new Headers(response.headers)
  headers.set('Cache-Control', 'public, max-age=0')
  headers.set('ETag', `W/${etag}`)

  const isUnchanged = request.headers
    .get('If-None-Match')
    ?.split(',')
    .some((tag) => tag.trim().replace(/^W\//, '') === etag)
  if (!isUnchanged) return new Response(response.body, { headers })

  void response.body?.cancel()
  headers.delete('Content-Length')
  headers.delete('Content-Type')
  return new Response(null, { status: 304, headers })
}

export function createNodeWebApp(options: NodeWebAppOptions = {}): Hono {
  const currentDir = path.dirname(fileURLToPath(import.meta.url))
  const clientDistDir = options.clientDistDir
    ? path.resolve(options.clientDistDir)
    : resolveDefaultClientDistDir(currentDir)
  const relativeClientRoot = path.relative(process.cwd(), clientDistDir) || '.'

  const indexHtmlPath = path.join(clientDistDir, 'index.html')
  if (!fs.existsSync(indexHtmlPath)) {
    throw new Error(`Built SPA index.html not found at ${indexHtmlPath}. Run 'pnpm build' first.`)
  }
  const indexHtmlTemplate = fs.readFileSync(indexHtmlPath, 'utf-8')

  const app = new Hono()
  const basePath = (options.basePath ?? env.NEXT_PUBLIC_BASE_PATH) || ''
  const rewritePath = (requestPath: string) => stripBasePath(requestPath, basePath)

  app.use('*', compress())

  const staticFiles = serveStatic({
    root: relativeClientRoot,
    rewriteRequestPath: rewritePath,
  })

  // Serve hashed Vite bundles with immutable caching; return 404 (never immutable SPA HTML) when absent.
  app.use(`${basePath}/assets/*`, async (c) =>
    finalizeImmutableAssetResponse(await staticFiles(c, async () => {})),
  )

  // Serve public static files (excluding index.html, which requires runtime attribute injection).
  app.use('*', async (c, next) => {
    const cleanPath = rewritePath(c.req.path)
    if (cleanPath === '/' || cleanPath === '/index.html' || !path.extname(cleanPath)) {
      return next()
    }
    const response = await staticFiles(c, async () => {})
    return response ? withRevalidation(c.req.raw, response) : next()
  })

  const webApp = createWebServerApp({
    getIndexHtml: () => indexHtmlTemplate,
    basePath,
  })

  app.route('/', webApp)
  return app
}
