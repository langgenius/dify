import type { RouteObject } from 'react-router'
import type { RouteHandle } from './handle'
import { routeTitle } from './title'

export const endUserRoutes: RouteObject = {
  handle: { routeGroup: 'end-user', startup: { shell: 'none' } } satisfies RouteHandle,
  lazy: {
    Component: () => import('./end-user/end-user-layout').then((m) => m.Component),
  },
  children: [
    {
      path: 'connections',
      handle: {
        title: routeTitle('app', ($) => $['endUser.myConnections']),
      } satisfies RouteHandle,
      lazy: {
        Component: () => import('./end-user/connections.route').then((m) => m.Component),
      },
    },
    {
      path: 'connections/:provider',
      handle: {
        title: (args) =>
          import('./end-user/provider-connections-title').then((m) =>
            m.resolveProviderConnectionsTitle(args),
          ),
      } satisfies RouteHandle,
      lazy: {
        Component: () => import('./end-user/provider-connections.route').then((m) => m.Component),
      },
    },
    {
      path: 'my-account',
      handle: {
        title: routeTitle('accountSettings', ($) => $['account.myAccount']),
      } satisfies RouteHandle,
      lazy: {
        Component: () => import('./end-user/my-account.route').then((m) => m.Component),
      },
    },
    {
      path: 'my-apps',
      handle: {
        title: routeTitle('app', ($) => $['endUser.myApps']),
      } satisfies RouteHandle,
      lazy: {
        Component: () => import('./end-user/my-apps.route').then((m) => m.Component),
      },
    },
  ],
}
