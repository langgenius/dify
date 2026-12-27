import type { ComponentType } from 'react'
import type { RouteObject } from 'react-router'
import type { RouteHandle } from './handle'
import { searchParamsToRecord } from '@/utils/url-path'
import { consoleDatasetsRoute } from './console-datasets.routes'
import { ConsoleNotFound } from './console/not-found'
import { lazyDetailSidebarHandle } from './handle'
import { redirectRoute } from './redirect'
import { consoleLoader, pageDataLoader } from './startup-loaders'
import { routeTitle } from './title'

const loadExternalAgentSidebar = (): Promise<ComponentType> =>
  import('@/features/agent-v2/external-agent/detail-sidebar-slot').then(
    (m) => m.ExternalAgentDetailSidebarSlot,
  )

/** Catches page errors below the console layout, so navigation stays usable when a page fails. */
const withConsoleErrorBoundary = (children: RouteObject[]): RouteObject[] => [
  {
    lazy: {
      ErrorBoundary: () => import('./console/console-layout').then((m) => m.ConsoleErrorBoundary),
    },
    children,
  },
]

export const consoleRoutes: RouteObject = {
  ...consoleLoader,
  lazy: {
    Component: () => import('./console/console-layout').then((m) => m.Component),
  },
  handle: {
    routeGroup: 'console',
    i18nPreload: 'bundle',
    startup: { shell: 'main', requireSession: true },
  } satisfies RouteHandle,
  children: withConsoleErrorBoundary([
    {
      index: true,
      ...pageDataLoader('/', { waitAtStartup: true }),
      lazy: {
        Component: () => import('./console/home.route').then((m) => m.Component),
      },
      handle: {
        title: routeTitle('navigation', ($) => $['mainNav.home']),
      } satisfies RouteHandle,
    },
    {
      path: 'apps',
      ...pageDataLoader('/apps', { waitAtStartup: true }),
      lazy: {
        Component: () => import('./console/apps.route').then((m) => m.Component),
      },
      handle: {
        title: routeTitle('navigation', ($) => $['menus.apps']),
      } satisfies RouteHandle,
    },
    {
      path: 'collaboration-demo',
      lazy: {
        Component: () => import('./console/collaboration-demo.route').then((m) => m.Component),
      },
      handle: {
        title: routeTitle('collaborationDemo', ($) => $.title),
        startup: { shell: 'none' },
      } satisfies RouteHandle,
    },
    {
      path: 'contacts',
      lazy: {
        Component: () => import('./console/contacts/contacts.route').then((m) => m.Component),
      },
    },
    {
      path: 'explore/installed/:appId',
      ...redirectRoute(({ params }) => `/installed/${encodeURIComponent(params.appId!)}`),
    },
    {
      path: 'installed/:appId',
      lazy: {
        Component: () => import('./console/installed-app.route').then((m) => m.Component),
      },
    },
    {
      path: 'plugins',
      ...redirectRoute(async ({ searchParams }) => {
        const { resolveLegacyPluginsRedirect } =
          await import('../components/plugins/legacy-plugins-redirect')
        return resolveLegacyPluginsRedirect(searchParams)
      }),
    },
    {
      path: 'published-apps',
      ...pageDataLoader('/published-apps'),
      lazy: {
        Component: () => import('./console/published-apps.route').then((m) => m.Component),
      },
      handle: {
        title: routeTitle('navigation', ($) => $['mainNav.publishedApps']),
      } satisfies RouteHandle,
    },
    {
      path: 'skills',
      ...pageDataLoader('/skills'),
      lazy: {
        Component: () => import('./console/skills/skills.route').then((m) => m.Component),
      },
      handle: {
        title: routeTitle('skill', ($) => $['skillManagement.title']),
      } satisfies RouteHandle,
    },
    {
      path: 'skills/:skillId',
      lazy: {
        Component: () => import('./console/skills/skill-detail.route').then((m) => m.Component),
      },
      handle: {
        startup: { shell: 'none' },
      } satisfies RouteHandle,
    },
    {
      path: 'tools',
      ...redirectRoute(async ({ searchParams }) => {
        const { getIntegrationRedirectPathByLegacyToolsSearchParams } =
          await import('../components/integrations/routes')
        return getIntegrationRedirectPathByLegacyToolsSearchParams(
          searchParamsToRecord(searchParams),
        )
      }),
    },
    {
      path: 'templates',
      children: [
        {
          index: true,
          lazy: {
            Component: () => import('./console/templates/templates.route').then((m) => m.Component),
          },
        },
        {
          path: '*',
          lazy: {
            Component: () => import('./console/templates/templates.route').then((m) => m.Component),
          },
        },
      ],
    },
    {
      path: 'marketplace',
      handle: {
        title: routeTitle('navigation', ($) => $['mainNav.marketplace']),
      } satisfies RouteHandle,
      children: [
        {
          index: true,
          lazy: {
            Component: () =>
              import('./console/marketplace/marketplace.route').then((m) => m.Component),
          },
        },
        {
          path: 'creator/:uniqueHandle',
          lazy: {
            Component: () => import('./console/marketplace/creator.route').then((m) => m.Component),
          },
        },
      ],
    },
    {
      path: 'integrations',
      lazy: {
        Component: () =>
          import('./console/integrations/integrations-layout').then((m) => m.Component),
      },
      handle: {
        title: (args) =>
          import('./console/integrations/integrations-title').then((m) =>
            m.resolveIntegrationsTitle(args),
          ),
      } satisfies RouteHandle,
      children: [
        {
          index: true,
          lazy: {
            Component: () =>
              import('./console/integrations/integrations.route').then((m) => m.Component),
          },
        },
        {
          path: '*',
          ...pageDataLoader('/integrations/*', { waitAtStartup: true }),
          lazy: {
            Component: () =>
              import('./console/integrations/integrations.route').then((m) => m.Component),
          },
        },
      ],
    },
    {
      path: 'snippets',
      children: [
        {
          index: true,
          lazy: {
            Component: () => import('./console/snippets/snippets.route').then((m) => m.Component),
          },
        },
        {
          path: ':snippetId',
          lazy: {
            handle: lazyDetailSidebarHandle(
              () =>
                import('../components/snippets/components/snippet-detail-sidebar').then(
                  (m) => m.SnippetDetailSidebar,
                ),
              { startup: { shell: 'detail' } },
            ),
          },
          children: [
            {
              index: true,
              ...redirectRoute(
                ({ params }) => `/snippets/${encodeURIComponent(params.snippetId!)}/orchestrate`,
              ),
            },
            {
              path: 'evaluation',
              lazy: {
                Component: () =>
                  import('./console/snippets/evaluation.route').then((m) => m.Component),
              },
            },
            {
              path: 'orchestrate',
              lazy: {
                Component: () =>
                  import('./console/snippets/orchestrate.route').then((m) => m.Component),
              },
            },
          ],
        },
      ],
    },
    {
      path: 'app/:appId',
      ...pageDataLoader('/app/:appId'),
      lazy: {
        Component: () => import('./console/app-detail/app-detail-layout').then((m) => m.Component),
        handle: lazyDetailSidebarHandle(
          () =>
            import('../components/app-sidebar/app-detail-sidebar').then((m) => m.AppDetailSidebar),
          { startup: { shell: 'detail', panel: true } },
        ),
      },
      children: [
        {
          path: 'access-config',
          lazy: {
            Component: () =>
              import('./console/app-detail/access-config.route').then((m) => m.Component),
          },
        },
        {
          path: 'access-point',
          lazy: {
            Component: () =>
              import('./console/app-detail/access-point.route').then((m) => m.Component),
          },
        },
        {
          path: 'annotations',
          lazy: {
            Component: () =>
              import('./console/app-detail/annotations.route').then((m) => m.Component),
          },
        },
        {
          path: 'configuration',
          ...pageDataLoader('/app/:appId/configuration'),
          lazy: {
            Component: () =>
              import('./console/app-detail/configuration.route').then((m) => m.Component),
          },
        },
        {
          path: 'deploy',
          lazy: {
            Component: () => import('./console/app-detail/deploy.route').then((m) => m.Component),
          },
        },
        {
          path: 'evaluation',
          lazy: {
            Component: () =>
              import('./console/app-detail/evaluation.route').then((m) => m.Component),
          },
        },
        {
          path: 'logs',
          lazy: {
            Component: () => import('./console/app-detail/logs.route').then((m) => m.Component),
          },
        },
        {
          path: 'overview',
          lazy: {
            Component: () =>
              import('./console/app-detail/overview/overview.route').then((m) => m.Component),
          },
        },
        {
          path: 'workflow',
          lazy: {
            Component: () => import('./console/app-detail/workflow.route').then((m) => m.Component),
          },
          handle: {
            startup: { panel: false },
          } satisfies RouteHandle,
        },
      ],
    },
    {
      path: 'agents',
      lazy: {
        Component: () => import('./console/agents/agents-layout').then((m) => m.Component),
      },
      children: [
        {
          index: true,
          ...pageDataLoader('/agents', { waitAtStartup: true }),
          lazy: {
            Component: () => import('./console/agents/agents.route').then((m) => m.Component),
          },
          handle: {
            title: routeTitle('agentRoster', ($) => $['roster.title']),
          } satisfies RouteHandle,
        },
        {
          path: ':agentId',
          ...pageDataLoader('/agents/:agentId'),
          lazy: {
            Component: () =>
              import('./console/agents/agent-detail-layout').then((m) => m.Component),
            handle: lazyDetailSidebarHandle(
              () =>
                import('@/features/agent-v2/agent-detail/detail-sidebar').then(
                  (m) => m.AgentDetailSidebar,
                ),
              { startup: { shell: 'detail', agentV2Only: true } },
            ),
          },
          children: [
            {
              index: true,
              ...redirectRoute(
                ({ params }) => `/agents/${encodeURIComponent(params.agentId!)}/configure`,
              ),
            },
            {
              path: 'access',
              lazy: {
                Component: () => import('./console/agents/access.route').then((m) => m.Component),
              },
            },
            {
              path: 'access-config',
              lazy: {
                Component: () =>
                  import('./console/agents/access-config.route').then((m) => m.Component),
              },
            },
            {
              path: 'configure',
              ...pageDataLoader('/agents/:agentId/configure'),
              lazy: {
                Component: () =>
                  import('./console/agents/configure.route').then((m) => m.Component),
              },
            },
            {
              path: 'evaluation',
              lazy: {
                Component: () =>
                  import('./console/agents/evaluation.route').then((m) => m.Component),
              },
            },
            {
              path: 'logs',
              lazy: {
                Component: () => import('./console/agents/logs.route').then((m) => m.Component),
              },
            },
            {
              path: 'monitoring',
              lazy: {
                Component: () =>
                  import('./console/agents/monitoring.route').then((m) => m.Component),
              },
            },
          ],
        },
      ],
    },
    {
      path: 'external-agent',
      lazy: {
        Component: () =>
          import('./console/external-agent/external-agent-layout').then((m) => m.Component),
      },
      children: [
        {
          path: ':agentId',
          lazy: {
            handle: lazyDetailSidebarHandle(loadExternalAgentSidebar, {
              startup: { shell: 'detail', agentV2Only: true },
            }),
          },
          children: [
            {
              path: 'monitoring',
              lazy: {
                Component: () =>
                  import('./console/external-agent/monitoring.route').then((m) => m.Component),
              },
              handle: {
                title: routeTitle('agentRoster', ($) => $['external.overview.monitoring']),
              } satisfies RouteHandle,
            },
            {
              path: 'overview',
              lazy: {
                Component: () =>
                  import('./console/external-agent/overview.route').then((m) => m.Component),
              },
              handle: {
                title: routeTitle('agentRoster', ($) => $['external.overview.title']),
              } satisfies RouteHandle,
            },
          ],
        },
      ],
    },
    consoleDatasetsRoute,
    {
      path: '*',
      Component: ConsoleNotFound,
      handle: {
        startup: { shell: 'none', requireSession: false },
        i18nPreload: 'none',
      } satisfies RouteHandle,
    },
  ]),
}
