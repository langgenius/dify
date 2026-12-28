import type { RouteMountPoint } from '@dify/web-sdk/contracts'
import type { RouteObject } from 'react-router'
import { extensionRoutesByMount } from 'virtual:dify-extension-routes'

export function getExtensionRoutes(mount: RouteMountPoint): RouteObject[] {
  return [...(extensionRoutesByMount[mount] ?? [])]
}
