import type { ProxyRequestLike } from '@/features/app-access-error/document-response'
import { Buffer } from 'node:buffer'
import { env } from '@/env'
import {
  getWebAppDocumentResponse,
  resolveRequestUrl,
} from '@/features/app-access-error/document-response'
import { CONSENT_PAGE_PATHS } from '@/features/auth-consent/consent-page-paths'
import {
  canUseLogExportDownloadFrame,
  LOG_EXPORT_AUTO_DOWNLOAD_PARAM,
} from '@/features/log-export/utils'

const NECESSARY_DOMAIN =
  '*.sentry.io http://localhost:* http://127.0.0.1:* https://analytics.google.com googletagmanager.com *.googletagmanager.com https://www.google-analytics.com https://cdn-cookieyes.com https://ungh.cc https://api2.amplitude.com *.amplitude.com'
const COOKIEYES_LOGGING_ORIGIN = 'https://log.cookieyes.com'
const CURRENT_PATHNAME_HEADER = 'x-dify-pathname'
const CURRENT_SEARCH_HEADER = 'x-dify-search'
const EMBEDDABLE_PATH_SEGMENTS = [
  '/agent',
  '/chat',
  '/chatbot',
  '/completion',
  '/webapp-signin',
  '/workflow',
]
const FRAME_ANCESTORS_NONE = "'none'"

const getHttpOrigin = (value: string | undefined) => {
  if (!value) return ''

  try {
    const url = new URL(value)
    return url.protocol === 'http:' || url.protocol === 'https:' ? url.origin : ''
  } catch {
    return ''
  }
}

const matchesPathSegment = (pathname: string, segments: string[]) =>
  segments.some((segment) => pathname === segment || pathname.startsWith(`${segment}/`))

export const canEmbedPath = (pathname: string) =>
  matchesPathSegment(pathname, EMBEDDABLE_PATH_SEGMENTS)

const appendFrameAncestors = (response: Response, frameOrigin: string) => {
  const existingCsp = response.headers.get('Content-Security-Policy')
  if (existingCsp?.includes('frame-ancestors')) return
  response.headers.set(
    'Content-Security-Policy',
    `${existingCsp ? `${existingCsp} ` : ''}frame-ancestors ${frameOrigin};`,
  )
}

const wrapResponseWithFrameProtection = (response: Response, pathname: string) => {
  // Published app routes are intentionally embeddable; all other routes default to clickjacking protection.
  const preventEmbedding =
    matchesPathSegment(pathname.toLowerCase(), CONSENT_PAGE_PATHS) ||
    (env.NEXT_PUBLIC_ALLOW_EMBED !== true && !canEmbedPath(pathname))

  if (preventEmbedding) {
    response.headers.set('X-Frame-Options', 'DENY')
    appendFrameAncestors(response, FRAME_ANCESTORS_NONE)
  }

  return response
}

function createPassThroughResponse(requestHeaders: Headers): Response {
  const responseHeaders = new Headers()
  requestHeaders.forEach((value, key) => {
    responseHeaders.set(`x-middleware-request-${key}`, value)
  })
  return new Response(null, { status: 200, headers: responseHeaders })
}

function stripConfiguredBasePath(pathname: string, basePath = env.NEXT_PUBLIC_BASE_PATH): string {
  if (!basePath) return pathname
  if (pathname === basePath) return '/'
  if (pathname.startsWith(`${basePath}/`)) return pathname.slice(basePath.length)
  return pathname
}

export async function proxy(request: ProxyRequestLike) {
  const url = resolveRequestUrl(request)
  const pathname = stripConfiguredBasePath(url.pathname)
  const { search } = url

  const requestHeaders = new Headers(request.headers)
  requestHeaders.delete('x-nonce')
  requestHeaders.set(CURRENT_PATHNAME_HEADER, pathname)
  requestHeaders.set(CURRENT_SEARCH_HEADER, search)

  // The download route sets its own same-origin frame policy and signed storage origin.
  if (
    /^\/log-exports\/[^/]+\/(?:conversation|workflow|agent)\/[^/]+\/[^/]+\/?$/.test(pathname) &&
    url.searchParams.get(LOG_EXPORT_AUTO_DOWNLOAD_PARAM) === '1' &&
    canUseLogExportDownloadFrame(request.headers)
  ) {
    return createPassThroughResponse(requestHeaders)
  }

  const isWhiteListEnabled =
    !!env.NEXT_PUBLIC_CSP_WHITELIST && process.env.NODE_ENV === 'production'
  if (!isWhiteListEnabled) {
    const response =
      (await getWebAppDocumentResponse(request, requestHeaders)) ??
      createPassThroughResponse(requestHeaders)
    return wrapResponseWithFrameProtection(response, pathname)
  }

  const turnstileOrigin = env.NEXT_PUBLIC_TURNSTILE_SITE_KEY
    ? ' https://challenges.cloudflare.com'
    : ''
  const whiteList = `${env.NEXT_PUBLIC_CSP_WHITELIST} ${NECESSARY_DOMAIN}${turnstileOrigin}`
  const marketplaceFrameOrigin = getHttpOrigin(env.NEXT_PUBLIC_MARKETPLACE_URL_PREFIX)
  const marketplaceFrameSrc = marketplaceFrameOrigin ? ` ${marketplaceFrameOrigin}` : ''
  // oxlint-disable-next-line no-restricted-properties -- Runs on the server, where crypto.randomUUID is always available.
  const nonce = Buffer.from(crypto.randomUUID()).toString('base64')
  const csp = `'nonce-${nonce}'`

  const scheme_source = 'data: mediastream: blob: filesystem:'

  const cspHeader = `
    default-src 'self' ${scheme_source} ${csp} ${whiteList};
    connect-src 'self' ${scheme_source} ${csp} ${whiteList} ${COOKIEYES_LOGGING_ORIGIN};
    script-src 'self' 'wasm-unsafe-eval' ${scheme_source} ${csp} ${whiteList};
    style-src 'self' 'unsafe-inline' ${scheme_source} ${whiteList};
    worker-src 'self' ${scheme_source} ${csp} ${whiteList};
    media-src 'self' ${scheme_source} ${csp} ${whiteList};
    frame-src 'self' ${scheme_source} ${whiteList}${marketplaceFrameSrc};
    img-src * data: blob:;
    font-src 'self';
    object-src 'none';
    base-uri 'self';
    form-action 'self';
    upgrade-insecure-requests;
`
  const contentSecurityPolicyHeaderValue = cspHeader.replace(/\s{2,}/g, ' ').trim()

  requestHeaders.set('x-nonce', nonce)
  requestHeaders.set('Content-Security-Policy', contentSecurityPolicyHeaderValue)

  const response =
    (await getWebAppDocumentResponse(request, requestHeaders)) ??
    createPassThroughResponse(requestHeaders)

  response.headers.set('Content-Security-Policy', contentSecurityPolicyHeaderValue)

  return wrapResponseWithFrameProtection(response, pathname)
}
