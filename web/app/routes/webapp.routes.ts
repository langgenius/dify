import type { RouteObject } from 'react-router'
import type { RouteHandle } from './handle'
import { translationsLoader } from './startup-loaders'
import { routeTitle } from './title'

export const webappUnavailableRoute: RouteObject = {
  path: 'webapp-unavailable',
  lazy: {
    Component: () => import('./webapp/unavailable.route').then((m) => m.Component),
  },
}

export const webappRoutes: RouteObject = {
  handle: { routeGroup: 'webapp', startup: { shell: 'none' } } satisfies RouteHandle,
  lazy: {
    Component: () => import('./webapp/webapp-layout').then((m) => m.Component),
  },
  children: [
    {
      ...translationsLoader,
      children: [
        {
          path: 'agent/:token',
          lazy: {
            Component: () => import('./webapp/agent.route').then((m) => m.Component),
          },
        },
        {
          path: 'chat/:token',
          lazy: {
            Component: () => import('./webapp/chat.route').then((m) => m.Component),
          },
        },
        {
          path: 'chatbot/:token',
          lazy: {
            Component: () => import('./webapp/chatbot.route').then((m) => m.Component),
          },
        },
        {
          path: 'completion/:token',
          lazy: {
            Component: () => import('./webapp/completion.route').then((m) => m.Component),
          },
        },
        {
          path: 'environment/chat/:token',
          lazy: {
            Component: () => import('./webapp/environment/chat.route').then((m) => m.Component),
          },
        },
        {
          path: 'environment/workflow/:token',
          lazy: {
            Component: () => import('./webapp/environment/workflow.route').then((m) => m.Component),
          },
        },
        {
          path: 'workflow/:token',
          lazy: {
            Component: () => import('./webapp/workflow.route').then((m) => m.Component),
          },
        },
      ],
    },
    {
      path: 'webapp-reset-password',
      handle: {
        title: routeTitle('login', ($) => $.resetPassword),
        startup: { shell: 'auth' },
      } satisfies RouteHandle,
      lazy: {
        Component: () =>
          import('./webapp/webapp-reset-password/webapp-reset-password-layout').then(
            (m) => m.Component,
          ),
      },
      children: [
        {
          index: true,
          lazy: {
            Component: () =>
              import('./webapp/webapp-reset-password/reset-password.route').then(
                (m) => m.Component,
              ),
          },
        },
        {
          path: 'check-code',
          handle: {
            title: routeTitle('login', ($) => $['checkCode.checkYourEmail']),
          } satisfies RouteHandle,
          lazy: {
            Component: () =>
              import('./webapp/webapp-reset-password/check-code.route').then((m) => m.Component),
          },
        },
        {
          path: 'set-password',
          handle: { title: routeTitle('login', ($) => $.changePassword) } satisfies RouteHandle,
          lazy: {
            Component: () =>
              import('./webapp/webapp-reset-password/set-password/set-password.route').then(
                (m) => m.Component,
              ),
          },
        },
      ],
    },
    {
      path: 'webapp-signin',
      handle: {
        title: routeTitle('login', ($) => $['webapp.login']),
        startup: { shell: 'auth' },
      } satisfies RouteHandle,
      lazy: {
        Component: () =>
          import('./webapp/webapp-signin/webapp-signin-layout').then((m) => m.Component),
      },
      children: [
        {
          index: true,
          lazy: {
            Component: () => import('./webapp/webapp-signin/signin.route').then((m) => m.Component),
          },
        },
        {
          path: 'check-code',
          lazy: {
            Component: () =>
              import('./webapp/webapp-signin/check-code.route').then((m) => m.Component),
          },
        },
      ],
    },
  ],
}
