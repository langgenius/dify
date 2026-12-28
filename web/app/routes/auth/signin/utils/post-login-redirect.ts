import { MCP_AUTHORIZATION_PARAMS } from '@/features/mcp-authorize/authorization-params'
import { getClientLoginFallback, resolveLoginRedirectTarget } from '@/utils/login-redirect'
import { createSessionStorageItem } from '@/utils/storage'
import { basePath } from '@/utils/var'
import { getEndUserSignInUrl } from './end-user-login'

const REDIRECT_URL_KEY = 'redirect_url'
const DEVICE_REDIRECT_KEY = 'dify_post_login_redirect'
const DEVICE_TTL_MS = 15 * 60 * 1000

type StoredDeviceRedirect = {
  target: string
  ts: number
}

const isStoredDeviceRedirect = (stored: unknown): stored is StoredDeviceRedirect =>
  typeof stored === 'object' &&
  stored !== null &&
  typeof (stored as StoredDeviceRedirect).target === 'string' &&
  typeof (stored as StoredDeviceRedirect).ts === 'number'

// Persists target across full-page redirects within the same tab (social
// OAuth, SSO IdP bounce). The storage item is tab-scoped so concurrent
// /device tabs don't clobber each other. 15-min TTL drops stale values.
// Same-origin + exact-path whitelist prevents open-redirect.
const deviceRedirectStorage = createSessionStorageItem(DEVICE_REDIRECT_KEY, {
  is: isStoredDeviceRedirect,
})

const ALLOWED: Record<string, ReadonlySet<string>> = {
  '/device': new Set(['user_code', 'sso_verified']),
  '/account/mcp/authorize': new Set(MCP_AUTHORIZATION_PARAMS),
  '/account/knowledge-agent/authorize': new Set(MCP_AUTHORIZATION_PARAMS),
  '/account/oauth/authorize': new Set([
    'client_id',
    'redirect_uri',
    'response_type',
    'scope',
    'state',
    'utm_source',
    'utm_medium',
    'utm_campaign',
    'utm_content',
    'utm_term',
    'slug',
  ]),
}

function validateDeviceRedirect(target: string): string | null {
  try {
    const safeTarget = resolveLoginRedirectTarget(target, {
      allowSameOriginAbsolute: true,
      currentOrigin: window.location.origin,
    })
    if (!safeTarget) return null

    const url = new URL(safeTarget.href, window.location.origin)
    if (url.origin !== window.location.origin) return null
    const allowedKeys = ALLOWED[url.pathname]
    if (!allowedKeys) return null
    for (const key of url.searchParams.keys()) {
      if (!allowedKeys.has(key)) return null
    }
    return url.pathname + (url.search || '')
  } catch {
    return null
  }
}

export function setPostLoginRedirect(value: string | null) {
  if (value === null) {
    deviceRedirectStorage.reset()
    return
  }
  const safe = validateDeviceRedirect(value)
  if (!safe) return
  deviceRedirectStorage.set({ target: safe, ts: Date.now() })
}

function getDeviceRedirect(): string | null {
  const stored = deviceRedirectStorage.get()
  deviceRedirectStorage.reset()
  if (!stored) return null
  if (Date.now() - stored.ts > DEVICE_TTL_MS) return null
  return validateDeviceRedirect(stored.target)
}

export function resolvePostLoginRedirect(searchParams?: URLSearchParams) {
  const currentOrigin = window.location.origin
  const fallback = getClientLoginFallback()
  const endUserSignIn = searchParams && getEndUserSignInUrl(searchParams)
  if (endUserSignIn)
    return {
      kind: 'absolute' as const,
      href: new URL(`${basePath}${endUserSignIn}`, currentOrigin).href,
    }

  if (searchParams?.has(REDIRECT_URL_KEY)) {
    // The sign-in link also saved its target; once used here it must not outlive this sign-in.
    setPostLoginRedirect(null)
    return (
      resolveLoginRedirectTarget(searchParams.get(REDIRECT_URL_KEY), {
        allowSameOriginAbsolute: true,
        currentOrigin,
      }) ?? fallback
    )
  }

  const device = getDeviceRedirect()
  if (device) return { kind: 'internal' as const, href: device }
  return fallback
}
