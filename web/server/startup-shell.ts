import {
  DETAIL_SIDEBAR_COOKIE_NAME,
  parseDetailSidebarMode,
} from '@/app/components/detail-sidebar/cookie'
import {
  MAIN_NAV_ROUTES,
  shouldHideMainNavigation,
  shouldUseDetailSidebar,
} from '@/app/components/main-nav/routes'
import { isAgentV2Enabled } from '@/features/agent-v2/feature-flag'
import { parseCookieHeader } from './html'

/** Console pages that no entry of the main navigation covers. */
const OTHER_CONSOLE_PATH_RE = /^\/(?:explore\/installed|installed|published-apps)(?:\/|$)/
const SESSION_COOKIE_NAMES = ['refresh_token', '__Host-refresh_token']

/**
 * Which navigation `index.html` outlines while the console starts: the main one, or the sidebar of a
 * detail page. Signed-out visitors get none, because they go on to the sign-in page. Neither do
 * those whose session cookie belongs to an API on another host, which this server cannot see.
 */
export function resolveStartupShell(pathname: string, headers: Pick<Headers, 'get'>) {
  const cookies = parseCookieHeader(headers.get('cookie'))
  if (!SESSION_COOKIE_NAMES.some((name) => cookies[name])) return undefined

  const isConsolePath =
    MAIN_NAV_ROUTES.some((route) => route.active(pathname)) || OTHER_CONSOLE_PATH_RE.test(pathname)
  if (!isConsolePath || shouldHideMainNavigation(pathname)) return undefined

  const hasDetailSidebar = shouldUseDetailSidebar(pathname, {
    agentV2Enabled: isAgentV2Enabled(),
    isCurrentWorkspaceDatasetOperator: false,
  })
  if (!hasDetailSidebar) return 'main'
  return `detail-${parseDetailSidebarMode(cookies[DETAIL_SIDEBAR_COOKIE_NAME])}` as const
}
