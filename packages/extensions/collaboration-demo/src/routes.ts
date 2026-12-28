import type { RouteHandle } from '@dify/web-sdk/routing'
import type { RouteObject } from 'react-router'
import { routeTitle } from '@dify/web-sdk/routing'

export const consoleRoutes: RouteObject[] = [
  {
    path: 'collaboration-demo',
    lazy: {
      Component: () => import('./page').then((m) => m.default),
    },
    handle: {
      title: routeTitle('collaborationDemo', ($) => $.title),
      startup: { shell: 'none' },
    } satisfies RouteHandle,
  },
]
