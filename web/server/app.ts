import { Hono } from 'hono'
import { env } from '@/env'
import { proxy } from '@/proxy'
import { canonicalizeRedirectPathname, stripBasePath } from '@/utils/url-path'
import { injectSpaHtmlRuntime, resolveRequestLocale } from './html'
import { injectRoutePreloads } from './route-preloads'
import { createServerRoutesApp } from './routes'
import { resolveStartupShell } from './startup-shell'

const IMMUTABLE_ASSET_CACHE_CONTROL = 'public, max-age=31536000, immutable'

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
  return new Response('Not Found', {
    status: 404,
    headers: { 'Cache-Control': 'no-store' },
  })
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

  const exploreRedirectPaths = basePath
    ? [`${basePath}/explore/apps`, '/explore/apps']
    : ['/explore/apps']

  for (const path of exploreRedirectPaths) {
    app.get(path, (c) => {
      const { search } = new URL(c.req.url)
      return c.redirect(`${basePath || '/'}${search}`, 308)
    })
  }

  // Tabs opened on the Next.js build still request its chunks. An HTML answer would load as a
  // script without an error and leave them waiting forever.
  for (const base of basePath ? [basePath, ''] : [''])
    app.all(`${base}/_next/*`, () => finalizeImmutableAssetResponse(undefined))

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

  // All remaining routes serve the SPA HTML document (or the 404/503 preflight results).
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
        ...(status === 404
          ? { 'data-app-unavailable': '1', 'data-app-unavailable-ip': clientIp }
          : { 'data-startup-shell': resolveStartupShell(pathname, c.req.raw.headers) }),
      },
    })

    headers.set('Content-Type', 'text/html; charset=utf-8')
    if (!headers.has('Cache-Control'))
      headers.set('Cache-Control', 'no-cache, no-store, must-revalidate')

    return new Response(html, { status, headers })
  })

  return app
}
