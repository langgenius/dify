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
 * the download. A failure is left to the navigation, which loads the same files and reports it.
 */
export function preloadRouteCode(href: string) {
  if (!href.startsWith('/') || href.startsWith('//')) return
  const { pathname } = new URL(href, 'http://localhost')
  for (const { route } of matchRoutes(preloadableRoutes, pathname) ?? [])
    if (typeof route.lazy === 'function') void route.lazy().catch(noop)
}
