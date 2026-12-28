import type { RouteObject } from 'react-router'
import type { RouteHandle } from './handle'
import { getExtensionRoutes } from '@/extensions/routes'
import { lazyDetailSidebarHandle } from './handle'
import { pageDataLoader } from './startup-loaders'
import { routeTitle } from './title'

export const consoleDatasetsRoute: RouteObject = {
  path: 'datasets',
  lazy: {
    Component: () => import('./console/datasets/datasets-layout').then((m) => m.Component),
  },
  children: [
    {
      index: true,
      ...pageDataLoader('/datasets'),
      lazy: {
        Component: () => import('./console/datasets/datasets-list.route').then((m) => m.Component),
      },
    },
    {
      path: 'connect',
      handle: {
        title: routeTitle(
          'onboarding',
          ($) => $['stepByStepTour.guides.knowledge.empty.connect.title'],
        ),
      } satisfies RouteHandle,
      lazy: {
        Component: () => import('./console/datasets/connect.route').then((m) => m.Component),
      },
    },
    {
      path: 'create',
      handle: {
        title: routeTitle(
          'onboarding',
          ($) => $['stepByStepTour.guides.knowledge.empty.create.title'],
        ),
      } satisfies RouteHandle,
      lazy: {
        Component: () => import('./console/datasets/create.route').then((m) => m.Component),
      },
    },
    {
      path: 'create-from-pipeline',
      handle: {
        title: routeTitle(
          'onboarding',
          ($) => $['stepByStepTour.guides.knowledge.empty.pipeline.title'],
        ),
      } satisfies RouteHandle,
      lazy: {
        Component: () =>
          import('./console/datasets/create-from-pipeline.route').then((m) => m.Component),
      },
    },
    ...getExtensionRoutes('console.datasets'),
    {
      path: ':datasetId',
      ...pageDataLoader('/datasets/:datasetId'),
      lazy: {
        Component: () =>
          import('./console/datasets/detail/dataset-detail-layout').then((m) => m.Component),
        handle: lazyDetailSidebarHandle(
          () =>
            import('../components/app-sidebar/dataset-detail-sidebar').then(
              (m) => m.DatasetDetailSidebar,
            ),
          { startup: { shell: 'detail', panel: true } },
        ),
      },
      children: [
        {
          path: 'access-config',
          lazy: {
            Component: () =>
              import('./console/datasets/detail/access-config.route').then((m) => m.Component),
          },
        },
        {
          path: 'api',
          lazy: {
            Component: () => import('./console/datasets/detail/api.route').then((m) => m.Component),
          },
        },
        {
          path: 'documents',
          ...pageDataLoader('/datasets/:datasetId/documents'),
          lazy: {
            Component: () =>
              import('./console/datasets/detail/documents/documents-list.route').then(
                (m) => m.Component,
              ),
          },
        },
        {
          path: 'documents/create',
          lazy: {
            Component: () =>
              import('./console/datasets/detail/documents/create.route').then((m) => m.Component),
          },
        },
        {
          path: 'documents/create-from-pipeline',
          handle: {
            startup: { panel: false },
          } satisfies RouteHandle,
          lazy: {
            Component: () =>
              import('./console/datasets/detail/documents/create-from-pipeline.route').then(
                (m) => m.Component,
              ),
          },
        },
        {
          path: 'documents/:documentId',
          lazy: {
            Component: () =>
              import('./console/datasets/detail/documents/document-detail.route').then(
                (m) => m.Component,
              ),
          },
        },
        {
          path: 'documents/:documentId/settings',
          lazy: {
            Component: () =>
              import('./console/datasets/detail/documents/document-settings.route').then(
                (m) => m.Component,
              ),
          },
        },
        {
          path: 'evaluation',
          lazy: {
            Component: () =>
              import('./console/datasets/detail/evaluation.route').then((m) => m.Component),
          },
        },
        {
          path: 'hitTesting',
          handle: {
            startup: { panel: false },
          } satisfies RouteHandle,
          lazy: {
            Component: () =>
              import('./console/datasets/detail/hit-testing.route').then((m) => m.Component),
          },
        },
        {
          path: 'pipeline',
          handle: {
            startup: { panel: false },
          } satisfies RouteHandle,
          lazy: {
            Component: () =>
              import('./console/datasets/detail/pipeline.route').then((m) => m.Component),
          },
        },
        {
          path: 'settings',
          lazy: {
            Component: () =>
              import('./console/datasets/detail/settings.route').then((m) => m.Component),
          },
        },
      ],
    },
  ],
}
