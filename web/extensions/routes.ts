import type { RouteObject } from 'react-router'
import type { RouteMountPoint } from './types'
import { extensionRoutesByMount } from 'virtual:dify-extension-routes'

export function getExtensionRoutes(mount: RouteMountPoint): RouteObject[] {
  return [...(extensionRoutesByMount[mount] ?? [])]
}
