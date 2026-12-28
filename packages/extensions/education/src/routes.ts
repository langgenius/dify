import type { RouteObject } from 'react-router'

export const standaloneRoutes: RouteObject[] = [
  {
    path: 'education',
    lazy: {
      Component: () => import('./education-layout').then((m) => m.Component),
    },
    children: [
      {
        path: 'apply',
        lazy: {
          Component: () => import('./apply/apply.route').then((m) => m.Component),
        },
      },
      {
        path: 'verify',
        lazy: {
          Component: () => import('./verify/verify.route').then((m) => m.Component),
        },
      },
    ],
  },
]
