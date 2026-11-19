import { basePath } from '@/utils/var'

const WEB_APP_ROUTE_SEGMENTS = new Set(['agent', 'chat', 'chatbot', 'completion', 'workflow'])
const WEB_APP_SIGNIN_SEGMENTS = new Set(['webapp-signin', 'check-code', 'login'])

export const WEBAPP_PORTAL_LOGIN_CODE = 'login_code'

export function withWebAppPortalLoginCode(destination: URL, loginCode: string) {
  const url = new URL(destination)
  url.searchParams.set(WEBAPP_PORTAL_LOGIN_CODE, loginCode)
  return url
}

export type WebAppAddress =
  | {
      kind: 'default'
      code: string
    }
  | {
      kind: 'environment'
      code: string
    }

export function getWebAppRouteSegment(mode: string) {
  return mode === 'completion' || mode === 'workflow' ? mode : 'chat'
}

const normalizePath = (path: string) => (path.startsWith('/') ? path : `/${path}`)

export const removeWebAppBasePath = (pathname: string) => {
  const prefix = basePath.replace(/\/$/, '')
  if (prefix && (pathname === prefix || pathname.startsWith(`${prefix}/`)))
    return pathname.slice(prefix.length) || '/'
  return pathname
}

export const parseWebAppRoute = (pathname: string): WebAppAddress | null => {
  const segments = pathname.split('/').filter(Boolean)
  if (segments[0] === 'environment') {
    const [, route, code, ...rest] = segments
    if (!route || !code || rest.length > 0 || !WEB_APP_ROUTE_SEGMENTS.has(route)) return null
    return { kind: 'environment', code }
  }

  const [route, code, ...rest] = segments
  const isConversationMigration =
    route === 'chat' && rest.length === 1 && rest[0] === 'migrate-conversations'
  if (
    !route ||
    !code ||
    (rest.length > 0 && !isConversationMigration) ||
    !WEB_APP_ROUTE_SEGMENTS.has(route)
  )
    return null
  if (WEB_APP_SIGNIN_SEGMENTS.has(code)) return null
  return { kind: 'default', code }
}

export const parseWebAppAddress = (pathname: string): WebAppAddress | null =>
  parseWebAppRoute(removeWebAppBasePath(pathname))

export const resolveWebAppAddress = (): WebAppAddress | null => {
  if (typeof globalThis.location === 'undefined') return null

  const currentAddress = parseWebAppAddress(globalThis.location.pathname)
  if (currentAddress) return currentAddress

  const redirectParam = new URLSearchParams(globalThis.location.search).get('redirect_url')
  if (!redirectParam) return null

  try {
    const redirectUrl = new URL(redirectParam, globalThis.location.origin)
    const address = parseWebAppAddress(redirectUrl.pathname)
    if (address) return address
    return parseWebAppAddress(
      new URL(decodeURIComponent(redirectParam), globalThis.location.origin).pathname,
    )
  } catch {
    return null
  }
}

export const getWebAppApiPath = (address: WebAppAddress | null, path: string) => {
  const normalizedPath = normalizePath(path)
  if (!address || address.kind === 'default') return normalizedPath
  return `/environment/${address.code}${normalizedPath}`
}

export const getWebAppScopeKey = (address: WebAppAddress) => {
  if (address.kind === 'default') return address.code
  return `environment:${address.code}`
}

export const getWebAppPassportKey = (address: WebAppAddress) => getWebAppScopeKey(address)

export const getWebAppConversationScopeId = (address: WebAppAddress | null, appId?: string) => {
  if (!appId) return ''
  if (address?.kind === 'environment') return getWebAppScopeKey(address)
  return appId
}

const isUnscopedDifyWebAppPath = (path: string) => {
  const pathname = normalizePath(path).split('?')[0] || ''
  return (
    pathname === '/login' ||
    pathname === '/logout' ||
    pathname.startsWith('/email-code-login') ||
    pathname.startsWith('/forgot-password') ||
    pathname.startsWith('/enterprise/sso/') ||
    // Core validates the form's upload grant; only grant issuance goes through the environment gateway.
    pathname === '/human-input/v2/files' ||
    pathname === '/human-input/v2/files/remote'
  )
}

export const getWebAppPublicApiPath = (address: WebAppAddress | null, path: string) => {
  if (!address || address.kind === 'default' || isUnscopedDifyWebAppPath(path))
    return normalizePath(path)
  return getWebAppApiPath(address, path)
}
