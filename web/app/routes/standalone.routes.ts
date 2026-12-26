import type { RouteObject } from 'react-router'
import type { RouteHandle } from './handle'
import { ExploreAppsRedirect } from './standalone/explore-apps-redirect'
import { accountLoader, translationsLoader } from './startup-loaders'
import { routeTitle } from './title'
import { webappUnavailableRoute } from './webapp.routes'

export const standaloneRoutes: RouteObject[] = [
  {
    path: 'explore/apps',
    Component: ExploreAppsRedirect,
  },
  webappUnavailableRoute,
  {
    path: 'log-exports/:workspaceId/:kind/:appId/:taskId',
    ...translationsLoader,
    handle: {
      i18nPreload: 'bundle',
      title: routeTitle('appLog', ($) => $['export.title']),
    } satisfies RouteHandle,
    lazy: {
      Component: () =>
        import('./standalone/log-exports/log-exports.route').then((m) => m.Component),
    },
  },
  {
    path: 'oauth-callback',
    handle: { title: routeTitle('login', ($) => $.signBtn) } satisfies RouteHandle,
    lazy: {
      Component: () =>
        import('./standalone/oauth-callback/oauth-callback.route').then((m) => m.Component),
    },
  },
  {
    path: 'create-workspace',
    handle: { startup: { shell: 'auth' } } satisfies RouteHandle,
    lazy: {
      Component: () =>
        import('./standalone/create-workspace/create-workspace-layout').then((m) => m.Component),
    },
    children: [
      {
        index: true,
        handle: {
          title: routeTitle('common', ($) => $['workspace.create.title']),
        } satisfies RouteHandle,
        lazy: {
          Component: () =>
            import('./standalone/create-workspace/create-workspace.route').then((m) => m.Component),
        },
      },
    ],
  },
  {
    path: 'account',
    ...accountLoader,
    handle: { i18nPreload: 'bundle', startup: { shell: 'none' } } satisfies RouteHandle,
    lazy: {
      Component: () => import('./standalone/account/account-layout').then((m) => m.Component),
    },
    children: [
      {
        index: true,
        handle: {
          title: routeTitle('navigation', ($) => $['menus.account']),
        } satisfies RouteHandle,
        lazy: {
          Component: () => import('./standalone/account/account.route').then((m) => m.Component),
        },
      },
    ],
  },
  {
    path: 'chat/:token/migrate-conversations',
    lazy: {
      Component: () =>
        import('./standalone/migrate-conversations/migrate-conversations-layout').then(
          (m) => m.Component,
        ),
    },
    children: [
      {
        index: true,
        handle: { title: routeTitle('login', ($) => $['history.title']) } satisfies RouteHandle,
        lazy: {
          Component: () =>
            import('./standalone/migrate-conversations/migrate-conversations.route').then(
              (m) => m.Component,
            ),
        },
      },
    ],
  },
  {
    path: 'education',
    lazy: {
      Component: () => import('./standalone/education/education-layout').then((m) => m.Component),
    },
    children: [
      {
        path: 'apply',
        lazy: {
          Component: () =>
            import('./standalone/education/apply/apply.route').then((m) => m.Component),
        },
      },
      {
        path: 'verify',
        lazy: {
          Component: () =>
            import('./standalone/education/verify/verify.route').then((m) => m.Component),
        },
      },
    ],
  },
]
