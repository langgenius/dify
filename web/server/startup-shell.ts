import {
  DETAIL_SIDEBAR_COOKIE_NAME,
  parseDetailSidebarMode,
} from '@/app/components/detail-sidebar/cookie'
import {
  MAIN_NAV_ROUTES,
  shouldHideMainNavigation,
  shouldUseDetailSidebar,
} from '@/app/components/main-nav/routes'
import { env } from '@/env'
import { isAgentV2Enabled } from '@/features/agent-v2/feature-flag'
import { parseCookieHeader } from './html'

/** Console pages that no entry of the main navigation covers. */
const OTHER_CONSOLE_PATH_RE = /^\/(?:explore\/installed|installed|published-apps)(?:\/|$)/
/** Pages inside `AuthShell` or its look-alike. */
const AUTH_PATH_RE =
  /^\/(?:account\/[^/]+\/authorize|activate|create-workspace|device|forgot-password|init|install|reset-password|signin|signup|webapp-reset-password|webapp-signin)(?:\/|$)/
const SESSION_COOKIE_NAMES = ['refresh_token', '__Host-refresh_token']

/** An API on another host keeps its cookies from this server, unless they share a cookie domain. */
function canSeeSessionCookie(headers: Pick<Headers, 'get'>) {
  const host = headers.get('host')
  if (env.NEXT_PUBLIC_COOKIE_DOMAIN || !host) return !!env.NEXT_PUBLIC_COOKIE_DOMAIN
  const page = `http://${host}`
  return new URL(env.NEXT_PUBLIC_API_PREFIX ?? '', page).hostname === new URL(page).hostname
}

/**
 * Which surfaces the startup screen in `index.html` draws while the app starts: those of the
 * console, of a detail page with its sidebar, or of the sign-in card, where signed-out visitors of
 * the console end up.
 */
export function resolveStartupShell(pathname: string, headers: Pick<Headers, 'get'>) {
  if (AUTH_PATH_RE.test(pathname)) return 'auth'

  const isConsolePath =
    MAIN_NAV_ROUTES.some((route) => route.active(pathname)) || OTHER_CONSOLE_PATH_RE.test(pathname)
  if (!isConsolePath) return undefined

  const cookies = parseCookieHeader(headers.get('cookie'))
  if (!SESSION_COOKIE_NAMES.some((name) => cookies[name]))
    return canSeeSessionCookie(headers) ? 'auth' : undefined

  if (shouldHideMainNavigation(pathname)) return undefined

  const hasDetailSidebar = shouldUseDetailSidebar(pathname, {
    agentV2Enabled: isAgentV2Enabled(),
    isCurrentWorkspaceDatasetOperator: false,
  })
  if (!hasDetailSidebar) return 'main'
  return `detail-${parseDetailSidebarMode(cookies[DETAIL_SIDEBAR_COOKIE_NAME])}` as const
}

/**
 * Detail pages with a panel for their content next to the sidebar, like the layouts of apps and
 * datasets. Canvases and the retrieval test have none.
 */
const CONTENT_PANEL_PATH_RE =
  /^\/(?:app\/[^/]+\/(?!workflow)|datasets\/(?!new\/)[^/]+\/(?!pipeline|hitTesting|documents\/create-from-pipeline))/

/** The attributes of the document that the startup screen in `index.html` reads. */
export const getStartupAttributes = (pathname: string, headers: Pick<Headers, 'get'>) => ({
  'data-startup-shell': resolveStartupShell(pathname, headers),
  'data-startup-panel': CONTENT_PANEL_PATH_RE.test(pathname) ? '' : undefined,
})
