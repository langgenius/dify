import type { RouteObject } from 'react-router'
import type { RouteHandle } from './handle'

export const humanInputRoutes: RouteObject = {
  handle: { routeGroup: 'human-input', startup: { shell: 'none' } } satisfies RouteHandle,
  lazy: {
    Component: () => import('./human-input/human-input-layout').then((m) => m.Component),
  },
  children: [
    {
      path: 'form/:token',
      lazy: {
        Component: () => import('./human-input/form/form.route').then((m) => m.Component),
      },
    },
    {
      path: 'form-v2/:token',
      lazy: {
        Component: () => import('./human-input/form-v2/form-v2.route').then((m) => m.Component),
      },
    },
    {
      path: 'human-input/:formToken',
      lazy: {
        Component: () => import('./human-input/console-form.route').then((m) => m.Component),
      },
    },
    {
      path: 'human-input/backstage/:formToken',
      lazy: {
        Component: () => import('./human-input/backstage-form.route').then((m) => m.Component),
      },
    },
  ],
}
