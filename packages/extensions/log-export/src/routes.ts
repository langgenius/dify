import type { RouteHandle } from '@dify/web-sdk/routing'
import type { RouteObject } from 'react-router'
import { routeTitle, translationsLoader } from '@dify/web-sdk/routing'

export const standaloneRoutes: RouteObject[] = [
  {
    path: 'log-exports/:workspaceId/:kind/:appId/:taskId',
    ...translationsLoader,
    handle: {
      i18nPreload: 'bundle',
      title: routeTitle('appLog', ($) => $['export.title']),
    } satisfies RouteHandle,
    lazy: {
      Component: () => import('./log-exports.route').then((m) => m.Component),
    },
  },
]
