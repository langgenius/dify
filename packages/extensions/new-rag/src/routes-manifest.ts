import type { RouteHandle } from '@dify/web-sdk/routing'
import type { RouteObject } from 'react-router'
import { routeTitle } from '@dify/web-sdk/routing'

export const consoleDatasetsRoutes: RouteObject[] = [
  {
    path: 'new',
    lazy: {
      Component: () => import('./route-pages/knowledge-space-gate-layout').then((m) => m.Component),
    },
    children: [
      {
        path: 'create',
        handle: {
          title: routeTitle('knowledgeCreate', ($) => $.createTitle),
          startup: { shell: 'none' },
        } satisfies RouteHandle,
        lazy: {
          Component: () => import('./route-pages/create.route').then((m) => m.Component),
        },
      },
      {
        path: ':knowledgeSpaceId',
        handle: {
          startup: { shell: 'none' },
        } satisfies RouteHandle,
        lazy: {
          Component: () => import('./route-pages/space-layout').then((m) => m.Component),
        },
        children: [
          {
            index: true,
            lazy: {
              Component: () => import('./route-pages/overview.route').then((m) => m.Component),
            },
          },
          {
            path: 'documents',
            lazy: {
              Component: () => import('./route-pages/documents.route').then((m) => m.Component),
            },
          },
          {
            path: 'documents/:documentId',
            lazy: {
              Component: () =>
                import('./route-pages/document-detail.route').then((m) => m.Component),
            },
          },
          {
            path: 'quality',
            lazy: {
              Component: () => import('./route-pages/quality.route').then((m) => m.Component),
            },
          },
          {
            path: 'retrieval',
            lazy: {
              Component: () => import('./route-pages/retrieval.route').then((m) => m.Component),
            },
          },
          {
            path: 'settings',
            lazy: {
              Component: () => import('./route-pages/settings.route').then((m) => m.Component),
            },
          },
          {
            path: 'sources',
            lazy: {
              Component: () => import('./route-pages/sources.route').then((m) => m.Component),
            },
          },
          {
            path: 'sources/new',
            lazy: {
              Component: () => import('./route-pages/sources-new.route').then((m) => m.Component),
            },
          },
          {
            path: 'tidy',
            lazy: {
              Component: () => import('./route-pages/tidy.route').then((m) => m.Component),
            },
          },
        ],
      },
    ],
  },
]
