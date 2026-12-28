import type { RouteManifestNode, StartupShellPolicy } from '@/app/routes/handle'
import { matchRoutes } from 'react-router'
import { routeManifest } from 'virtual:dify-route-manifest'
import {
  DETAIL_SIDEBAR_COOKIE_NAME,
  parseDetailSidebarMode,
} from '@/app/components/detail-sidebar/cookie'
import { env } from '@/env'
import { isAgentV2Enabled } from '@/features/agent-v2/feature-flag'
import { parseCookieHeader } from './html'

const SESSION_COOKIE_NAMES = ['refresh_token', '__Host-refresh_token']

type IndexStartupRoute = {
  index: true
  caseSensitive?: boolean
  startup?: StartupShellPolicy
}

type NonIndexStartupRoute = {
  index?: false
  path?: string
  caseSensitive?: boolean
  startup?: StartupShellPolicy
  children?: StartupRouteObject[]
}

type StartupRouteObject = IndexStartupRoute | NonIndexStartupRoute

const MISSING_INDEX_STARTUP: StartupShellPolicy = {
  panel: false,
}

function hasIndexRoute(nodes: readonly RouteManifestNode[]): boolean {
  return nodes.some(
    (node) =>
      node.index ||
      (node.path === undefined && node.children !== undefined && hasIndexRoute(node.children)),
  )
}

function toStartupRoutes(nodes: readonly RouteManifestNode[]): StartupRouteObject[] {
  return nodes.map((node): StartupRouteObject => {
    if (node.index) {
      return { index: true, startup: node.startup }
    }
    const caseSensitive = node.path !== undefined && node.path !== '*' ? true : undefined
    if (!node.children) {
      return { path: node.path, caseSensitive, startup: node.startup }
    }
    const children = toStartupRoutes(node.children)
    return {
      path: node.path,
      caseSensitive,
      startup: node.startup,
      children:
        node.path === undefined || hasIndexRoute(node.children)
          ? children
          : [{ index: true, startup: MISSING_INDEX_STARTUP }, ...children],
    }
  })
}

const STARTUP_ROUTES: StartupRouteObject[] = [
  {
    path: '/',
    children: toStartupRoutes(routeManifest.routes),
  },
]

/** An API on another host keeps its cookies from this server, unless they share a cookie domain. */
function canSeeSessionCookie(headers: Pick<Headers, 'get'>) {
  const host = headers.get('host')
  if (env.NEXT_PUBLIC_COOKIE_DOMAIN || !host) return !!env.NEXT_PUBLIC_COOKIE_DOMAIN
  const page = `http://${host}`
  return new URL(env.NEXT_PUBLIC_API_PREFIX ?? '', page).hostname === new URL(page).hostname
}

function resolveStartupPolicy(pathname: string): StartupShellPolicy | undefined {
  const matches = matchRoutes(STARTUP_ROUTES, pathname)
  if (!matches) return undefined
  let merged: StartupShellPolicy = {}
  for (const { route } of matches) {
    const policy = (route as StartupRouteObject).startup
    if (!policy) continue
    merged = {
      ...merged,
      ...policy,
      // Reset nested panel/agentV2 flags when a child switches shell kind (e.g. detail -> none).
      ...(policy.shell !== undefined && policy.shell !== merged.shell
        ? {
            panel: policy.panel ?? false,
            agentV2Only: policy.agentV2Only ?? false,
          }
        : undefined),
    }
  }
  return merged
}

/**
 * Which surfaces the startup screen in `index.html` draws while the app starts: those of the
 * console, of a detail page with its sidebar, or of the sign-in card, where signed-out visitors of
 * the console end up.
 */
export function resolveStartupShell(pathname: string, headers: Pick<Headers, 'get'>) {
  const policy = resolveStartupPolicy(pathname)
  if (!policy) return undefined
  if (policy.shell === 'auth') return 'auth'

  const cookies = parseCookieHeader(headers.get('cookie'))
  if (policy.requireSession && !SESSION_COOKIE_NAMES.some((name) => cookies[name]))
    return canSeeSessionCookie(headers) ? 'auth' : undefined

  if (!policy.shell || policy.shell === 'none') return undefined

  if (policy.shell === 'detail' && (!policy.agentV2Only || isAgentV2Enabled()))
    return `detail-${parseDetailSidebarMode(cookies[DETAIL_SIDEBAR_COOKIE_NAME])}` as const

  return 'main'
}

/** The attributes of the document that the startup screen in `index.html` reads. */
export const getStartupAttributes = (pathname: string, headers: Pick<Headers, 'get'>) => {
  const policy = resolveStartupPolicy(pathname)
  return {
    'data-startup-shell': resolveStartupShell(pathname, headers),
    'data-startup-panel': policy?.panel ? '' : undefined,
  }
}
