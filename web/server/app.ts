import { Hono } from 'hono'
import { env } from '@/env'
import { APP_UNAVAILABLE_IP_HEADER } from '@/features/app-access-error/document-constants'
import { proxy } from '@/proxy'
import { canonicalizeRedirectPathname, stripBasePath } from '@/utils/url-path'
import { injectSpaHtmlRuntime, resolveRequestLocale } from './html'
import { createServerRoutesApp, getServerRoutePatterns } from './routes'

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

const CONSOLE_ACCESS_TOKEN_COOKIE_RE = /(?:^|;\s*)(?:__Host-)?access_token=[^;\s]+/
const CONSOLE_REFRESH_TOKEN_COOKIE_RE = /(?:^|;\s*)(?:__Host-)?refresh_token=[^;\s]+/

const CONSOLE_PATH_PREFIXES = [
  '/agents',
  '/app',
  '/apps',
  '/collaboration-demo',
  '/datasets',
  '/education-apply',
  '/evaluation',
  '/explore',
  '/external-agent',
  '/marketplace',
  '/plugins',
  '/published-apps',
  '/snippets',
  '/templates',
  '/tools',
]

function isConsoleDocumentPath(pathname: string): boolean {
  if (pathname === '/') return true
  return CONSOLE_PATH_PREFIXES.some(
    (prefix) => pathname === prefix || pathname.startsWith(`${prefix}/`),
  )
}

function copySecurityHeaders(source: Headers, target: Headers) {
  for (const headerName of ['content-security-policy', 'x-frame-options', 'cache-control']) {
    const value = source.get(headerName)
    if (value) target.set(headerName, value)
  }
}

export function createWebServerApp({
  getIndexHtml,
  basePath: basePathOption,
}: WebServerOptions): Hono {
  const app = new Hono()
  const basePath = (basePathOption ?? env.NEXT_PUBLIC_BASE_PATH) || ''
  const serverRoutes = createServerRoutesApp(basePath)

  app.use('*', async (c, next) => {
    const requestUrl = new URL(c.req.url)
    if (requestUrl.pathname.length > 1 && requestUrl.pathname.endsWith('/')) {
      return c.redirect(
        `${canonicalizeRedirectPathname(requestUrl.pathname)}${requestUrl.search}`,
        308,
      )
    }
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

  // Server HTTP routes (`/auth/refresh`, `/log-exports/...`) with proxy security headers applied.
  app.on(['GET'], getServerRoutePatterns(basePath), async (c) => {
    const gate = await proxy(c.req.raw)
    const routeResponse = await serverRoutes.fetch(c.req.raw)
    const headers = new Headers(routeResponse.headers)
    if (!headers.has('content-security-policy') && !headers.has('x-frame-options')) {
      copySecurityHeaders(gate.headers, headers)
    }
    return new Response(routeResponse.body, {
      status: routeResponse.status,
      headers,
    })
  })

  // All remaining routes serve the SPA HTML document (or 404/503/307 preflight gates).
  app.all('*', async (c) => {
    const gate = await proxy(c.req.raw)
    if (gate.status === 503) {
      return gate
    }

    if (gate.status === 200 && (c.req.method === 'GET' || c.req.method === 'HEAD')) {
      const requestUrl = new URL(c.req.url)
      const strippedPathname = stripBasePath(requestUrl.pathname, basePath)
      const cookieHeader = c.req.header('cookie') ?? ''
      if (
        isConsoleDocumentPath(strippedPathname) &&
        !CONSOLE_ACCESS_TOKEN_COOKIE_RE.test(cookieHeader) &&
        CONSOLE_REFRESH_TOKEN_COOKIE_RE.test(cookieHeader)
      ) {
        const redirectTarget = `${strippedPathname}${requestUrl.search}`
        const redirectHeaders = new Headers({
          'Cache-Control': 'no-store',
          Location: `${basePath}/auth/refresh?redirect_url=${encodeURIComponent(redirectTarget)}`,
        })
        copySecurityHeaders(gate.headers, redirectHeaders)
        redirectHeaders.set('Cache-Control', 'no-store')
        return new Response(null, {
          status: 307,
          headers: redirectHeaders,
        })
      }
    }

    const nonce = gate.headers.get('x-middleware-request-x-nonce') ?? undefined
    const clientIp =
      gate.headers.get(`x-middleware-request-${APP_UNAVAILABLE_IP_HEADER}`) ?? undefined
    const isUnavailableDocument = gate.status === 404
    const template = await getIndexHtml(c.req.raw)
    const locale = resolveRequestLocale(c.req.raw.headers)
    const html = injectSpaHtmlRuntime(template, {
      locale,
      nonce,
      extraAttributes: {
        ...(basePathOption !== undefined ? { 'data-base-path': basePath } : undefined),
        ...(isUnavailableDocument
          ? {
              'data-app-unavailable': '1',
              'data-app-unavailable-ip': clientIp,
            }
          : undefined),
      },
    })

    const headers = new Headers({
      'Content-Type': 'text/html; charset=utf-8',
      'Cache-Control': 'no-cache, no-store, must-revalidate',
    })
    copySecurityHeaders(gate.headers, headers)

    return new Response(html, {
      status: gate.status,
      headers,
    })
  })

  return app
}
