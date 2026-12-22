import { Buffer } from 'node:buffer'
import { env } from '@/env'
import { getWebAppDocumentRejection } from '@/features/app-access-error/document-response'
import { CONSENT_PAGE_PATHS } from '@/features/auth-consent/consent-page-paths'
import {
  canUseLogExportDownloadFrame,
  LOG_EXPORT_AUTO_DOWNLOAD_PARAM,
} from '@/features/log-export/utils'
import { decodePathname, stripBasePath } from '@/utils/url-path'

const NECESSARY_DOMAIN =
  '*.sentry.io http://localhost:* http://127.0.0.1:* https://analytics.google.com googletagmanager.com *.googletagmanager.com https://www.google-analytics.com https://cdn-cookieyes.com https://ungh.cc https://api2.amplitude.com *.amplitude.com'
const COOKIEYES_LOGGING_ORIGIN = 'https://log.cookieyes.com'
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

type DocumentGate = {
  status: 200 | 404 | 503
  /** Security and cache headers for the response. */
  headers: Headers
  nonce?: string
  clientIp?: string
}

/** The client router decodes paths and ignores the case of the base path, so this does too. */
const isConsentPagePath = (requestPathname: string) =>
  matchesPathSegment(
    stripBasePath(
      decodePathname(requestPathname).toLowerCase(),
      env.NEXT_PUBLIC_BASE_PATH.toLowerCase(),
    ),
    CONSENT_PAGE_PATHS,
  )

const applyFrameProtection = (headers: Headers, pathname: string, isConsentPage: boolean) => {
  // Published app routes are intentionally embeddable; all other routes default to clickjacking protection.
  const preventEmbedding =
    isConsentPage || (env.NEXT_PUBLIC_ALLOW_EMBED !== true && !canEmbedPath(pathname))
  if (!preventEmbedding) return

  const csp = headers.get('Content-Security-Policy')
  headers.set('X-Frame-Options', 'DENY')
  headers.set(
    'Content-Security-Policy',
    `${csp ? `${csp} ` : ''}frame-ancestors ${FRAME_ANCESTORS_NONE};`,
  )
}

export async function proxy(request: Request): Promise<DocumentGate> {
  const url = new URL(request.url)
  const pathname = stripBasePath(url.pathname, env.NEXT_PUBLIC_BASE_PATH)

  // The download route sets its own same-origin frame policy and signed storage origin.
  if (
    /^\/log-exports\/[^/]+\/(?:conversation|workflow|agent)\/[^/]+\/[^/]+\/?$/.test(pathname) &&
    url.searchParams.get(LOG_EXPORT_AUTO_DOWNLOAD_PARAM) === '1' &&
    canUseLogExportDownloadFrame(request.headers)
  )
    return { status: 200, headers: new Headers() }

  const rejection = await getWebAppDocumentRejection(request)
  const headers = new Headers(rejection ? { 'Cache-Control': 'no-store' } : undefined)
  const csp = createContentSecurityPolicy()
  if (csp) headers.set('Content-Security-Policy', csp.value)
  applyFrameProtection(headers, pathname, isConsentPagePath(url.pathname))

  return { status: 200, ...rejection, headers, nonce: csp?.nonce }
}

function createContentSecurityPolicy() {
  if (!env.NEXT_PUBLIC_CSP_WHITELIST || process.env.NODE_ENV !== 'production') return undefined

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
  return { value: cspHeader.replace(/\s{2,}/g, ' ').trim(), nonce }
}
