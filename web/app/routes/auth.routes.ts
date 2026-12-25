import type { RouteObject } from 'react-router'
import type { RouteHandle } from './handle'
import { resolveSignInTitle } from './auth/signin/signin-title'
import { redirectRoute } from './redirect'
import { namespacesLoader } from './startup-loaders'
import { routeTitle } from './title'

export const authRoutes: RouteObject = {
  ...namespacesLoader('common', 'login'),
  lazy: {
    Component: () => import('./auth/auth-layout').then((m) => m.Component),
  },
  handle: {
    routeGroup: 'auth',
    i18nPreload: 'namespaces',
    startup: { shell: 'auth' },
  } satisfies RouteHandle,
  children: [
    {
      path: 'account/knowledge-agent/authorize',
      // Agents that registered before the consent page served every MCP server still open this URL.
      ...redirectRoute(({ searchParams }) => `/account/mcp/authorize?${searchParams}`),
    },
    {
      path: 'account/mcp/authorize',
      lazy: {
        Component: () => import('./auth/account/mcp-authorize.route').then((m) => m.Component),
      },
    },
    {
      path: 'account/oauth/authorize',
      lazy: {
        Component: () =>
          import('./auth/account/oauth-authorize/oauth-authorize.route').then((m) => m.Component),
      },
    },
    {
      path: 'activate',
      lazy: {
        Component: () => import('./auth/activate/activate.route').then((m) => m.Component),
      },
    },
    {
      path: 'device',
      lazy: {
        Component: () => import('./auth/device/device.route').then((m) => m.Component),
      },
    },
    {
      path: 'forgot-password',
      ...redirectRoute(({ searchParams }) => {
        const query = searchParams.toString()
        return query ? `/reset-password?${query}` : '/reset-password'
      }),
    },
    {
      path: 'init',
      lazy: {
        Component: () => import('./auth/init/init.route').then((m) => m.Component),
      },
      handle: {
        title: routeTitle('login', ($) => $.adminInitPassword),
      } satisfies RouteHandle,
    },
    {
      path: 'install',
      lazy: {
        Component: () => import('./auth/install/install.route').then((m) => m.Component),
      },
      handle: {
        title: routeTitle('login', ($) => $.setAdminAccount),
      } satisfies RouteHandle,
    },
    {
      path: 'reset-password',
      children: [
        {
          index: true,
          lazy: {
            Component: () =>
              import('./auth/reset-password/reset-password.route').then((m) => m.Component),
          },
          handle: {
            title: routeTitle('login', ($) => $.resetPassword),
          } satisfies RouteHandle,
        },
        {
          path: 'check-code',
          lazy: {
            Component: () =>
              import('./auth/reset-password/check-code/check-code.route').then((m) => m.Component),
          },
          handle: {
            title: routeTitle('login', ($) => $['checkCode.checkYourEmail']),
          } satisfies RouteHandle,
        },
        {
          path: 'set-password',
          lazy: {
            Component: () =>
              import('./auth/reset-password/set-password/set-password.route').then(
                (m) => m.Component,
              ),
          },
          handle: {
            title: routeTitle('login', ($) => $.changePassword),
          } satisfies RouteHandle,
        },
      ],
    },
    {
      path: 'signin',
      children: [
        {
          index: true,
          ...namespacesLoader('accountSettings'),
          lazy: {
            Component: () => import('./auth/signin/signin.route').then((m) => m.Component),
          },
          handle: {
            title: resolveSignInTitle,
          } satisfies RouteHandle,
        },
        {
          path: 'check-code',
          lazy: {
            Component: () =>
              import('./auth/signin/check-code/check-code.route').then((m) => m.Component),
          },
          handle: {
            title: routeTitle('login', ($) => $['checkCode.checkYourEmail']),
          } satisfies RouteHandle,
        },
        {
          path: 'invite-settings',
          lazy: {
            Component: () =>
              import('./auth/signin/invite-settings/invite-settings.route').then(
                (m) => m.Component,
              ),
          },
        },
      ],
    },
    {
      path: 'signup',
      children: [
        {
          index: true,
          lazy: {
            Component: () => import('./auth/signup/signup.route').then((m) => m.Component),
          },
          handle: {
            title: routeTitle('login', ($) => $['signup.createAccount']),
          } satisfies RouteHandle,
        },
        {
          path: 'check-code',
          lazy: {
            Component: () =>
              import('./auth/signup/check-code/check-code.route').then((m) => m.Component),
          },
          handle: {
            title: routeTitle('login', ($) => $['checkCode.checkYourEmail']),
          } satisfies RouteHandle,
        },
        {
          path: 'set-password',
          lazy: {
            Component: () =>
              import('./auth/signup/set-password/set-password.route').then((m) => m.Component),
          },
          handle: {
            title: routeTitle('login', ($) => $.changePassword),
          } satisfies RouteHandle,
        },
      ],
    },
  ],
}
