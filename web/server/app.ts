import { Hono } from 'hono'
import { env } from '@/env'
import { proxy } from '@/proxy'
import { canonicalizeRedirectPathname, stripBasePath } from '@/utils/url-path'
import { injectSpaHtmlRuntime, resolveRequestLocale } from './html'
import { injectRoutePreloads } from './route-preloads'
import { createServerRoutesApp } from './routes'
import { getStartupAttributes } from './startup-shell'

const IMMUTABLE_ASSET_CACHE_CONTROL = 'public, max-age=31536000, immutable'

/** Paths of other services, as in `docker/nginx/conf.d/default.conf.template`. */
const BACKEND_PATH_RE =
  /^\/(?:console\/api|api|v1|openapi|files|e|mcp|socket\.io|triggers|callbacks\/human-input|\.well-known)(?:\/|$)/
const STATIC_FILE_RE =
  /\.(?:avif|bmp|css|gif|ico|jpe?g|js|json|map|md|mjs|mp3|mp4|onnx|otf|pdf|png|svg|ttf|txt|wasm|webm|webmanifest|webp|woff2?|xml)$/i

const notFound = () =>
  new Response('Not Found', { status: 404, headers: { 'Cache-Control': 'no-store' } })

/**
 * Whether a page may answer. For anything else, the document would tell a webhook sender that its
 * delivery succeeded, or hand an API client HTML with a success status.
 */
function isDocumentRequest(request: Request, pathname: string) {
  if (request.method !== 'GET' && request.method !== 'HEAD') return false
  if (BACKEND_PATH_RE.test(pathname)) return false
  // Page parameters can look like a file, so opening an address always reaches the client router.
  return !STATIC_FILE_RE.test(pathname) || !!request.headers.get('accept')?.includes('text/html')
}

export function finalizeImmutableAssetResponse(
  response: Response | null | undefined | void,
): Response {
  if (response && response.status < 400) {
    if (response.status === 200) {
      const headers = new Headers(response.headers)
      headers.set('Cache-Control', IMMUTABLE_ASSET_CACHE_CONTROL)
      return new Response(response.body, {
        status: response.status,
        headers,
      })
    }
    return response
  }
  return notFound()
}

export type WebServerOptions = {
  getIndexHtml: (request: Request) => Promise<string> | string
  basePath?: string
}

export function createWebServerApp({
  getIndexHtml,
  basePath: basePathOption,
}: WebServerOptions): Hono {
  const app = new Hono()
  const basePath = (basePathOption ?? env.NEXT_PUBLIC_BASE_PATH) || ''

  app.use('*', async (c, next) => {
    const { pathname, search } = new URL(c.req.url)
    const canonicalPathname = canonicalizeRedirectPathname(pathname)
    if (pathname !== canonicalPathname) return c.redirect(`${canonicalPathname}${search}`, 308)
    return next()
  })

  // Tabs opened on the Next.js build still request its chunks. An HTML answer would load as a
  // script without an error and leave them waiting forever.
  for (const base of basePath ? [basePath, ''] : ['']) app.all(`${base}/_next/*`, notFound)

  // The log export download frame sets its own policy; every other server route gets the default.
  app.route(
    '/',
    createServerRoutesApp(basePath, async (c, next) => {
      const gate = await proxy(c.req.raw)
      await next()
      if (c.res.headers.has('content-security-policy') || c.res.headers.has('x-frame-options'))
        return
      gate.headers.forEach((value, name) => c.res.headers.set(name, value))
    }),
  )

  app.use('*', async (c, next) => {
    const pathname = stripBasePath(new URL(c.req.url).pathname, basePath)
    return isDocumentRequest(c.req.raw, pathname) ? next() : notFound()
  })

  // All remaining routes serve the SPA HTML document or a preflight rejection.
  app.all('*', async (c) => {
    const { status, headers, nonce, clientIp } = await proxy(c.req.raw)
    if (status === 503) return new Response(null, { status, headers })

    const locale = resolveRequestLocale(c.req.raw.headers)
    const pathname = stripBasePath(new URL(c.req.url).pathname, basePath)
    const template = injectRoutePreloads(
      await getIndexHtml(c.req.raw),
      status === 200 ? { pathname, locale } : undefined,
    )
    const html = injectSpaHtmlRuntime(template, {
      locale,
      nonce,
      extraAttributes: {
        ...(basePathOption !== undefined ? { 'data-base-path': basePath } : undefined),
        ...(status === 403 || status === 404
          ? {
              'data-app-unavailable': '1',
              'data-app-unavailable-status': status === 403 ? '403' : undefined,
              'data-app-unavailable-ip': clientIp,
            }
          : getStartupAttributes(pathname, c.req.raw.headers)),
      },
    })

    headers.set('Content-Type', 'text/html; charset=utf-8')
    if (!headers.has('Cache-Control'))
      headers.set('Cache-Control', 'no-cache, no-store, must-revalidate')

    return new Response(html, { status, headers })
  })

  return app
}
