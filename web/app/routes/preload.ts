import type { RouteObject } from 'react-router'
import { noop } from 'es-toolkit/function'
import { matchRoutes } from 'react-router'

let preloadableRoutes: RouteObject[] = []

/** Called with the router's routes, which this module cannot import: they reach every link. */
export function setPreloadableRoutes(routes: RouteObject[]) {
  preloadableRoutes = routes
}

/**
 * Downloads the code of the route behind an internal link, so that opening it does not start with
 * the download. Supports both function `lazy` and React Router v8 granular `LazyRouteObject`. A
 * failure is left to the navigation.
 */
export function preloadRouteCode(href: string) {
  if (!href.startsWith('/') || href.startsWith('//')) return
  const { pathname } = new URL(href, 'http://localhost')
  for (const { route } of matchRoutes(preloadableRoutes, pathname) ?? []) {
    const { lazy } = route
    if (typeof lazy === 'function') {
      void lazy().catch(noop)
    } else if (lazy && typeof lazy === 'object') {
      for (const loadProperty of Object.values(lazy)) {
        if (typeof loadProperty === 'function') void loadProperty().catch(noop)
      }
    }
  }
}
