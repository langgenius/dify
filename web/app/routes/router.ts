import type { RouteObject } from 'react-router'
import { createBrowserRouter } from 'react-router'
import { env } from '@/env'
import { captureOAuthRegistrationSignal } from '../oauth-registration-signal'
import { authRoutes } from './auth.routes'
import { consoleRoutes } from './console.routes'
import { ConsoleNotFound } from './console/not-found'
import { endUserRoutes } from './end-user.routes'
import {
  AppRouteErrorBoundary,
  CanonicalPathOutlet,
  RootErrorBoundary,
  RootHydrateFallback,
} from './helpers'
import { humanInputRoutes } from './human-input.routes'
import { setPreloadableRoutes } from './preload'
import { RootLayout } from './root'
import { standaloneRoutes } from './standalone.routes'
import { systemFeaturesLoader } from './startup-loaders'
import { webappRoutes } from './webapp.routes'

const rootChildren: RouteObject[] = [
  ...standaloneRoutes,
  authRoutes,
  endUserRoutes,
  humanInputRoutes,
  webappRoutes,
  consoleRoutes,
]

function hasIndexRoute(routes: RouteObject[]): boolean {
  return routes.some(
    (route) =>
      route.index ||
      (route.path === undefined && route.children !== undefined && hasIndexRoute(route.children)),
  )
}

/** Matches paths case-sensitively, and shows the not-found page for a path that only has a layout. */
function withRouteDefaults(routes: RouteObject[]): RouteObject[] {
  return routes.map((route) => {
    const next: RouteObject =
      route.path !== undefined && route.path !== '*' ? { ...route, caseSensitive: true } : route
    if (!next.children) return next
    const children = withRouteDefaults(next.children)
    return {
      ...next,
      children:
        next.path === undefined || hasIndexRoute(children)
          ? children
          : [{ index: true, Component: ConsoleNotFound }, ...children],
    }
  })
}

export const appRoutes: RouteObject[] = withRouteDefaults([
  {
    path: '/',
    ...systemFeaturesLoader,
    Component: RootLayout,
    ErrorBoundary: RootErrorBoundary,
    HydrateFallback: RootHydrateFallback,
    children: [
      {
        Component: CanonicalPathOutlet,
        ErrorBoundary: AppRouteErrorBoundary,
        children: rootChildren,
      },
    ],
  },
])

/**
 * Clones object-form `lazy` descriptors before passing routes to `createBrowserRouter`.
 * React Router v8 shallow-copies route objects and clears `route.lazy[key] = undefined` in place
 * as each lazy property resolves, which would otherwise mutate module-level `appRoutes` across
 * HMR reloads or multiple router instances.
 */
function cloneLazyRouteObjects(routes: RouteObject[]): RouteObject[] {
  return routes.map((route) => {
    const lazy = route.lazy && typeof route.lazy === 'object' ? { ...route.lazy } : route.lazy
    if (!route.children) {
      return lazy === route.lazy ? route : { ...route, lazy }
    }
    return {
      ...route,
      ...(lazy !== route.lazy ? { lazy } : undefined),
      children: cloneLazyRouteObjects(route.children),
    }
  })
}

export function createAppRouter() {
  captureOAuthRegistrationSignal()
  setPreloadableRoutes(appRoutes)
  return createBrowserRouter(cloneLazyRouteObjects(appRoutes), {
    basename: env.NEXT_PUBLIC_BASE_PATH || '/',
  })
}
