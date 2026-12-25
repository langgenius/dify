import type { ComponentType } from 'react'
import type { UIMatch } from 'react-router'
import type { RouteTitle } from './title'

export type RouteGroup = 'auth' | 'console' | 'end-user' | 'human-input' | 'webapp'

export type StartupShellKind = 'auth' | 'main' | 'detail' | 'none'

export type I18nPreloadKind = 'bundle' | 'namespaces' | 'none'

export type StartupShellPolicy = {
  readonly shell?: StartupShellKind
  readonly panel?: boolean
  readonly requireSession?: boolean
  /** Detail sidebar applies only when Agent V2 is enabled; falls back to `main` otherwise. */
  readonly agentV2Only?: boolean
}

export type RouteHandle = {
  readonly routeGroup?: RouteGroup
  readonly detailSidebar?: ComponentType
  readonly title?: RouteTitle
  readonly startup?: StartupShellPolicy
  readonly i18nPreload?: I18nPreloadKind
}

export function lazyDetailSidebarHandle(
  loadSidebar: () => Promise<ComponentType>,
  meta: Omit<RouteHandle, 'detailSidebar'>,
): () => Promise<RouteHandle> {
  return () => loadSidebar().then((detailSidebar) => ({ ...meta, detailSidebar }))
}

export type RouteManifestNode = {
  readonly path?: string
  readonly index?: boolean
  readonly preloadModules?: readonly string[]
  readonly i18nPreload?: I18nPreloadKind
  readonly startup?: StartupShellPolicy
  readonly children?: readonly RouteManifestNode[]
}

export type RouteManifest = {
  readonly serverRouteSegments: readonly string[]
  readonly routes: readonly RouteManifestNode[]
}

function asRouteHandle(handle: unknown): RouteHandle | undefined {
  return typeof handle === 'object' && handle !== null ? (handle as RouteHandle) : undefined
}

export function getMatchedRouteGroup(matches: readonly UIMatch[]): RouteGroup | undefined {
  for (let idx = matches.length - 1; idx >= 0; idx -= 1) {
    const group = asRouteHandle(matches[idx]?.handle)?.routeGroup
    if (group) return group
  }
  return undefined
}

export function getMatchedDetailSidebar(matches: readonly UIMatch[]): ComponentType | undefined {
  for (let idx = matches.length - 1; idx >= 0; idx -= 1) {
    const sidebar = asRouteHandle(matches[idx]?.handle)?.detailSidebar
    if (sidebar) return sidebar
  }
  return undefined
}

export function getMatchedRouteTitle(matches: readonly UIMatch[]): RouteTitle | undefined {
  for (let idx = matches.length - 1; idx >= 0; idx -= 1) {
    const title = asRouteHandle(matches[idx]?.handle)?.title
    if (title) return title
  }
  return undefined
}
