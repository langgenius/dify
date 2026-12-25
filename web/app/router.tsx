import type { RouteObject } from 'react-router'
import { createBrowserRouter } from 'react-router'
import { env } from '@/env'
import { searchParamsToRecord } from '@/utils/url-path'
import ConsoleNotFound from './(console)/not-found'
import RootLayout from './layout'
import { captureOAuthRegistrationSignal } from './oauth-registration-signal'
import { setPreloadableRoutes } from './route-code'
import { redirectRoute } from './route-redirect'
import {
  AppRouteErrorBoundary,
  CanonicalPathOutlet,
  ExploreAppsRedirect,
  RootErrorBoundary,
  RootHydrateFallback,
} from './router-helpers'
import { lazyLayout, lazyPage } from './router-lazy'
import {
  accountLoader,
  consoleLoader,
  namespacesLoader,
  pageDataLoader,
  systemFeaturesLoader,
  translationsLoader,
} from './startup-data'

const loadExternalAgentSidebar = () =>
  import('@/features/agent-v2/external-agent/detail-sidebar-slot').then(
    (mod) => mod.ExternalAgentDetailSidebarSlot,
  )

/** Catches page errors below the console layout, so navigation stays usable when a page fails. */
const withConsoleErrorBoundary = (children: RouteObject[]): RouteObject[] => [
  {
    lazy: async () => ({ ErrorBoundary: (await import('./console-route')).ConsoleErrorBoundary }),
    children,
  },
]

const rootChildren: RouteObject[] = [
  {
    path: 'explore/apps',
    Component: ExploreAppsRedirect,
  },
  {
    path: 'webapp-unavailable',
    ...lazyPage(() => import('./webapp-unavailable/page')),
  },
  {
    path: 'workspace-unavailable',
    ...accountLoader,
    ...lazyPage(() => import('./workspace-unavailable/page')),
  },
  {
    path: 'oauth-callback',
    ...lazyLayout(() => import('./oauth-callback/layout')),
    children: [
      {
        index: true,
        ...lazyPage(() => import('./oauth-callback/page')),
      },
    ],
  },
  {
    path: 'create-workspace',
    ...lazyLayout(() => import('./create-workspace/layout')),
    children: [
      {
        index: true,
        ...lazyPage(() => import('./create-workspace/page')),
      },
    ],
  },
  {
    path: 'account',
    ...accountLoader,
    ...lazyLayout(() => import('./account/layout')),
    children: [
      {
        index: true,
        ...lazyPage(() => import('./account/page')),
      },
    ],
  },
  {
    path: 'chat/:token/migrate-conversations',
    ...lazyLayout(() => import('./chat/[token]/migrate-conversations/layout')),
    children: [
      {
        index: true,
        ...lazyPage(() => import('./chat/[token]/migrate-conversations/page')),
      },
    ],
  },
  {
    path: 'education',
    ...lazyLayout(() => import('./education/layout')),
    children: [
      {
        path: 'apply',
        ...lazyPage(() => import('./education/apply/page')),
      },
      {
        path: 'verify',
        ...lazyPage(() => import('./education/verify/page')),
      },
    ],
  },

  // (auth) route group
  {
    ...namespacesLoader('common', 'login'),
    ...lazyLayout(() => import('./(auth)/layout'), { routeGroup: '(auth)' }),
    children: [
      {
        path: 'account/knowledge-agent/authorize',
        // Agents that registered before the consent page served every MCP server still open this URL.
        ...redirectRoute(({ searchParams }) => `/account/mcp/authorize?${searchParams}`),
      },
      {
        path: 'account/mcp/authorize',
        ...lazyPage(() => import('./(auth)/account/mcp/authorize/page')),
      },
      {
        path: 'account/oauth/authorize',
        ...lazyLayout(() => import('./(auth)/account/oauth/authorize/layout')),
        children: [
          {
            index: true,
            ...lazyPage(() => import('./(auth)/account/oauth/authorize/page')),
          },
        ],
      },
      {
        path: 'activate',
        ...lazyPage(() => import('./(auth)/activate/page')),
      },
      {
        path: 'device',
        ...lazyPage(() => import('./(auth)/device/page')),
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
        ...lazyPage(() => import('./(auth)/init/page')),
      },
      {
        path: 'install',
        ...lazyLayout(() => import('./(auth)/install/layout')),
        children: [
          {
            index: true,
            ...lazyPage(() => import('./(auth)/install/page')),
          },
        ],
      },
      {
        path: 'reset-password',
        ...lazyLayout(() => import('./(auth)/reset-password/layout')),
        children: [
          {
            index: true,
            ...lazyPage(() => import('./(auth)/reset-password/page')),
          },
          {
            path: 'check-code',
            ...lazyLayout(() => import('./(auth)/reset-password/check-code/layout')),
            children: [
              {
                index: true,
                ...lazyPage(() => import('./(auth)/reset-password/check-code/page')),
              },
            ],
          },
          {
            path: 'set-password',
            ...lazyLayout(() => import('./(auth)/reset-password/set-password/layout')),
            children: [
              {
                index: true,
                ...lazyPage(() => import('./(auth)/reset-password/set-password/page')),
              },
            ],
          },
        ],
      },
      {
        path: 'signin',
        children: [
          {
            index: true,
            ...namespacesLoader('accountSettings'),
            ...lazyPage(() => import('./(auth)/signin/page')),
          },
          {
            path: 'check-code',
            ...lazyLayout(() => import('./(auth)/signin/check-code/layout')),
            children: [
              {
                index: true,
                ...lazyPage(() => import('./(auth)/signin/check-code/page')),
              },
            ],
          },
          {
            path: 'invite-settings',
            ...lazyPage(() => import('./(auth)/signin/invite-settings/page')),
          },
        ],
      },
      {
        path: 'signup',
        ...lazyLayout(() => import('./(auth)/signup/layout')),
        children: [
          {
            index: true,
            ...lazyPage(() => import('./(auth)/signup/page')),
          },
          {
            path: 'check-code',
            ...lazyLayout(() => import('./(auth)/signup/check-code/layout')),
            children: [
              {
                index: true,
                ...lazyPage(() => import('./(auth)/signup/check-code/page')),
              },
            ],
          },
          {
            path: 'set-password',
            ...lazyLayout(() => import('./(auth)/signup/set-password/layout')),
            children: [
              {
                index: true,
                ...lazyPage(() => import('./(auth)/signup/set-password/page')),
              },
            ],
          },
        ],
      },
    ],
  },

  // (end-user) route group
  {
    ...lazyLayout(() => import('./(end-user)/layout'), { routeGroup: '(end-user)' }),
    children: [
      {
        path: 'connections',
        ...lazyPage(() => import('./(end-user)/connections/page')),
      },
      {
        path: 'connections/:provider',
        ...lazyPage(() => import('./(end-user)/connections/[provider]/page')),
      },
      {
        path: 'my-account',
        ...lazyPage(() => import('./(end-user)/my-account/page')),
      },
      {
        path: 'my-apps',
        ...lazyPage(() => import('./(end-user)/my-apps/page')),
      },
    ],
  },

  // (human-input) route group
  {
    ...lazyLayout(() => import('./(human-input)/layout'), { routeGroup: '(human-input)' }),
    children: [
      {
        path: 'form/:token',
        ...lazyPage(() => import('./(human-input)/form/[token]/page')),
      },
      {
        path: 'form-v2/:token',
        ...lazyPage(() => import('./(human-input)/form-v2/[token]/page')),
      },
      {
        path: 'human-input/:formToken',
        ...lazyPage(() => import('./(human-input)/human-input/[formToken]/page')),
      },
    ],
  },

  // (webapp) route group
  {
    ...lazyLayout(() => import('./(webapp)/layout'), { routeGroup: '(webapp)' }),
    children: [
      {
        ...translationsLoader,
        children: [
          {
            path: 'agent/:token',
            ...lazyPage(() => import('./(webapp)/agent/[token]/page')),
          },
          {
            path: 'chat/:token',
            ...lazyPage(() => import('./(webapp)/chat/[token]/page')),
          },
          {
            path: 'chatbot/:token',
            ...lazyPage(() => import('./(webapp)/chatbot/[token]/page')),
          },
          {
            path: 'completion/:token',
            ...lazyPage(() => import('./(webapp)/completion/[token]/page')),
          },
          {
            path: 'environment/chat/:token',
            ...lazyPage(() => import('./(webapp)/environment/chat/[token]/page')),
          },
          {
            path: 'environment/workflow/:token',
            ...lazyPage(() => import('./(webapp)/environment/workflow/[token]/page')),
          },
          {
            path: 'workflow/:token',
            ...lazyPage(() => import('./(webapp)/workflow/[token]/page')),
          },
        ],
      },
      {
        path: 'webapp-reset-password',
        ...lazyLayout(() => import('./(webapp)/webapp-reset-password/layout')),
        children: [
          {
            index: true,
            ...lazyPage(() => import('./(webapp)/webapp-reset-password/page')),
          },
          {
            path: 'check-code',
            ...lazyLayout(() => import('./(webapp)/webapp-reset-password/check-code/layout')),
            children: [
              {
                index: true,
                ...lazyPage(() => import('./(webapp)/webapp-reset-password/check-code/page')),
              },
            ],
          },
          {
            path: 'set-password',
            ...lazyLayout(() => import('./(webapp)/webapp-reset-password/set-password/layout')),
            children: [
              {
                index: true,
                ...lazyPage(() => import('./(webapp)/webapp-reset-password/set-password/page')),
              },
            ],
          },
        ],
      },
      {
        path: 'webapp-signin',
        ...lazyLayout(() => import('./(webapp)/webapp-signin/layout')),
        children: [
          {
            index: true,
            ...lazyPage(() => import('./(webapp)/webapp-signin/page')),
          },
          {
            path: 'check-code',
            ...lazyPage(() => import('./(webapp)/webapp-signin/check-code/page')),
          },
        ],
      },
    ],
  },

  // (console) route group
  {
    ...consoleLoader,
    lazy: async () => ({ Component: (await import('./console-route')).ConsoleRoute }),
    handle: { routeGroup: '(console)' },
    children: withConsoleErrorBoundary([
      {
        index: true,
        ...pageDataLoader('/', { waitAtStartup: true }),
        ...lazyPage(() => import('./(console)/page')),
      },
      {
        path: 'apps',
        ...pageDataLoader('/apps', { waitAtStartup: true }),
        ...lazyPage(() => import('./(console)/apps/page')),
      },
      {
        path: 'collaboration-demo',
        ...lazyPage(() => import('./(console)/collaboration-demo/page')),
      },
      {
        path: 'contacts',
        ...lazyPage(() => import('./(console)/contacts/page')),
      },
      {
        path: 'explore/installed/:appId',
        ...redirectRoute(({ params }) => `/installed/${encodeURIComponent(params.appId!)}`),
      },
      {
        path: 'installed/:appId',
        ...lazyPage(() => import('./(console)/installed/[appId]/page')),
      },
      {
        path: 'plugins',
        ...redirectRoute(async ({ searchParams }) => {
          const { resolveLegacyPluginsRedirect } =
            await import('./components/plugins/legacy-plugins-redirect')
          return resolveLegacyPluginsRedirect(searchParams)
        }),
      },
      {
        path: 'published-apps',
        ...pageDataLoader('/published-apps'),
        ...lazyPage(() => import('./(console)/published-apps/page')),
      },
      {
        path: 'skills',
        ...pageDataLoader('/skills'),
        ...lazyPage(() => import('./(console)/skills/page')),
      },
      {
        path: 'skills/:skillId',
        ...lazyPage(() => import('./(console)/skills/[skillId]/page')),
      },
      {
        path: 'tools',
        ...redirectRoute(async ({ searchParams }) => {
          const { getIntegrationRedirectPathByLegacyToolsSearchParams } =
            await import('./components/integrations/routes')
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
            ...lazyPage(() => import('./(console)/templates/[[...category]]/page')),
          },
          {
            path: '*',
            ...lazyPage(() => import('./(console)/templates/[[...category]]/page')),
          },
        ],
      },
      {
        path: 'marketplace',
        ...lazyLayout(() => import('./(console)/marketplace/layout')),
        children: [
          {
            index: true,
            ...lazyPage(() => import('./(console)/marketplace/page')),
          },
          {
            path: 'creator/:uniqueHandle',
            ...lazyPage(() => import('./(console)/marketplace/creator/[uniqueHandle]/page')),
          },
        ],
      },
      {
        path: 'integrations',
        ...lazyLayout(() => import('./(console)/integrations/layout')),
        children: [
          {
            ...lazyLayout(() => import('./(console)/integrations/[[...slug]]/layout')),
            children: [
              {
                index: true,
                ...lazyPage(() => import('./(console)/integrations/[[...slug]]/page')),
              },
              {
                path: '*',
                ...pageDataLoader('/integrations/*', { waitAtStartup: true }),
                ...lazyPage(() => import('./(console)/integrations/[[...slug]]/page')),
              },
            ],
          },
        ],
      },
      {
        path: 'snippets',
        children: [
          {
            index: true,
            ...lazyPage(() => import('./(console)/snippets/page')),
          },
          {
            path: ':snippetId',
            lazy: async () => {
              const { SnippetDetailSidebar } =
                await import('./components/snippets/components/snippet-detail-sidebar')
              return { handle: { detailSidebar: SnippetDetailSidebar } }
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
                ...lazyPage(() => import('./(console)/snippets/[snippetId]/evaluation/page')),
              },
              {
                path: 'orchestrate',
                ...lazyPage(() => import('./(console)/snippets/[snippetId]/orchestrate/page')),
              },
            ],
          },
        ],
      },
      {
        path: 'app/:appId',
        ...pageDataLoader('/app/:appId'),
        ...lazyLayout(() => import('./(console)/app/[appId]/layout'), {
          detailSidebar: () =>
            import('./components/app-sidebar/app-detail-sidebar').then(
              (mod) => mod.AppDetailSidebar,
            ),
        }),
        children: [
          {
            path: 'access-config',
            ...lazyPage(() => import('./(console)/app/[appId]/access-config/page')),
          },
          {
            path: 'access-point',
            ...lazyPage(() => import('./(console)/app/[appId]/access-point/page')),
          },
          {
            path: 'annotations',
            ...lazyPage(() => import('./(console)/app/[appId]/annotations/page')),
          },
          {
            path: 'configuration',
            ...pageDataLoader('/app/:appId/configuration'),
            ...lazyPage(() => import('./(console)/app/[appId]/configuration/page')),
          },
          {
            path: 'deploy',
            ...lazyPage(() => import('./(console)/app/[appId]/deploy/page')),
          },
          {
            path: 'evaluation',
            ...lazyPage(() => import('./(console)/app/[appId]/evaluation/page')),
          },
          {
            path: 'logs',
            ...lazyPage(() => import('./(console)/app/[appId]/logs/page')),
          },
          {
            path: 'overview',
            ...lazyPage(() => import('./(console)/app/[appId]/overview/page')),
          },
          {
            path: 'workflow',
            ...lazyPage(() => import('./(console)/app/[appId]/workflow/page')),
          },
        ],
      },
      {
        path: 'agents',
        ...lazyLayout(() => import('./(console)/agents/layout')),
        children: [
          {
            index: true,
            ...pageDataLoader('/agents', { waitAtStartup: true }),
            ...lazyPage(() => import('./(console)/agents/page')),
          },
          {
            path: ':agentId',
            ...pageDataLoader('/agents/:agentId'),
            ...lazyLayout(() => import('./(console)/agents/[agentId]/layout'), {
              detailSidebar: () =>
                import('@/features/agent-v2/agent-detail/detail-sidebar').then(
                  (mod) => mod.AgentDetailSidebar,
                ),
            }),
            children: [
              {
                index: true,
                ...redirectRoute(
                  ({ params }) => `/agents/${encodeURIComponent(params.agentId!)}/configure`,
                ),
              },
              {
                path: 'access',
                ...lazyPage(() => import('./(console)/agents/[agentId]/access/page')),
              },
              {
                path: 'access-config',
                ...lazyPage(() => import('./(console)/agents/[agentId]/access-config/page')),
              },
              {
                path: 'configure',
                ...lazyPage(() => import('./(console)/agents/[agentId]/configure/page')),
              },
              {
                path: 'evaluation',
                ...lazyPage(() => import('./(console)/agents/[agentId]/evaluation/page')),
              },
              {
                path: 'logs',
                ...lazyPage(() => import('./(console)/agents/[agentId]/logs/page')),
              },
              {
                path: 'monitoring',
                ...lazyPage(() => import('./(console)/agents/[agentId]/monitoring/page')),
              },
            ],
          },
        ],
      },
      {
        path: 'external-agent',
        ...lazyLayout(() => import('./(console)/external-agent/layout')),
        children: [
          {
            path: ':agentId/monitoring',
            ...lazyPage(() => import('./(console)/external-agent/[agentId]/monitoring/page'), {
              detailSidebar: loadExternalAgentSidebar,
            }),
          },
          {
            path: ':agentId/overview',
            ...lazyPage(() => import('./(console)/external-agent/[agentId]/overview/page'), {
              detailSidebar: loadExternalAgentSidebar,
            }),
          },
        ],
      },
      {
        path: 'datasets',
        ...lazyLayout(() => import('./(console)/datasets/layout')),
        children: [
          {
            index: true,
            ...pageDataLoader('/datasets'),
            ...lazyPage(() => import('./(console)/datasets/page')),
          },
          {
            path: 'connect',
            ...lazyPage(() => import('./(console)/datasets/connect/page')),
          },
          {
            path: 'create',
            ...lazyPage(() => import('./(console)/datasets/create/page')),
          },
          {
            path: 'create-from-pipeline',
            ...lazyPage(() => import('./(console)/datasets/create-from-pipeline/page')),
          },
          {
            path: 'new',
            ...lazyLayout(() => import('./(console)/datasets/new/layout')),
            children: [
              {
                path: 'create',
                ...lazyPage(() => import('./(console)/datasets/new/create/page')),
              },
              {
                path: ':knowledgeSpaceId',
                ...lazyLayout(() => import('./(console)/datasets/new/[knowledgeSpaceId]/layout')),
                children: [
                  {
                    index: true,
                    ...lazyPage(() => import('./(console)/datasets/new/[knowledgeSpaceId]/page')),
                  },
                  {
                    path: 'documents',
                    ...lazyPage(
                      () => import('./(console)/datasets/new/[knowledgeSpaceId]/documents/page'),
                    ),
                  },
                  {
                    path: 'documents/:documentId',
                    ...lazyPage(
                      () =>
                        import('./(console)/datasets/new/[knowledgeSpaceId]/documents/[documentId]/page'),
                    ),
                  },
                  {
                    path: 'quality',
                    ...lazyPage(
                      () => import('./(console)/datasets/new/[knowledgeSpaceId]/quality/page'),
                    ),
                  },
                  {
                    path: 'retrieval',
                    ...lazyPage(
                      () => import('./(console)/datasets/new/[knowledgeSpaceId]/retrieval/page'),
                    ),
                  },
                  {
                    path: 'settings',
                    ...lazyPage(
                      () => import('./(console)/datasets/new/[knowledgeSpaceId]/settings/page'),
                    ),
                  },
                  {
                    path: 'sources',
                    ...lazyPage(
                      () => import('./(console)/datasets/new/[knowledgeSpaceId]/sources/page'),
                    ),
                  },
                  {
                    path: 'sources/new',
                    ...lazyPage(
                      () => import('./(console)/datasets/new/[knowledgeSpaceId]/sources/new/page'),
                    ),
                  },
                  {
                    path: 'tidy',
                    ...lazyPage(
                      () => import('./(console)/datasets/new/[knowledgeSpaceId]/tidy/page'),
                    ),
                  },
                ],
              },
            ],
          },
          {
            path: ':datasetId',
            ...pageDataLoader('/datasets/:datasetId'),
            ...lazyLayout(() => import('./(console)/datasets/[datasetId]/layout'), {
              detailSidebar: () =>
                import('./components/app-sidebar/dataset-detail-sidebar').then(
                  (mod) => mod.DatasetDetailSidebar,
                ),
            }),
            children: [
              {
                path: 'access-config',
                ...lazyPage(() => import('./(console)/datasets/[datasetId]/access-config/page')),
              },
              {
                path: 'api',
                ...lazyPage(() => import('./(console)/datasets/[datasetId]/api/page')),
              },
              {
                path: 'documents',
                ...pageDataLoader('/datasets/:datasetId/documents'),
                ...lazyPage(() => import('./(console)/datasets/[datasetId]/documents/page')),
              },
              {
                path: 'documents/create',
                ...lazyPage(() => import('./(console)/datasets/[datasetId]/documents/create/page')),
              },
              {
                path: 'documents/create-from-pipeline',
                ...lazyPage(
                  () =>
                    import('./(console)/datasets/[datasetId]/documents/create-from-pipeline/page'),
                ),
              },
              {
                path: 'documents/:documentId',
                ...lazyPage(
                  () => import('./(console)/datasets/[datasetId]/documents/[documentId]/page'),
                ),
              },
              {
                path: 'documents/:documentId/settings',
                ...lazyPage(
                  () =>
                    import('./(console)/datasets/[datasetId]/documents/[documentId]/settings/page'),
                ),
              },
              {
                path: 'evaluation',
                ...lazyPage(() => import('./(console)/datasets/[datasetId]/evaluation/page')),
              },
              {
                path: 'hitTesting',
                ...lazyPage(() => import('./(console)/datasets/[datasetId]/hitTesting/page')),
              },
              {
                path: 'pipeline',
                ...lazyPage(() => import('./(console)/datasets/[datasetId]/pipeline/page')),
              },
              {
                path: 'settings',
                ...lazyPage(() => import('./(console)/datasets/[datasetId]/settings/page')),
              },
            ],
          },
        ],
      },
      {
        path: '*',
        Component: ConsoleNotFound,
      },
    ]),
  },
]

function hasIndexRoute(routes: RouteObject[]): boolean {
  return routes.some(
    (route) =>
      route.index ||
      (route.path === undefined && route.children !== undefined && hasIndexRoute(route.children)),
  )
}

/** Matches paths case-sensitively, and shows the not-found page for a path that only has a layout. */
function withRouteDefaults(routes: RouteObject[]): RouteObject[] {
  return routes.map((route) => {
    const next: RouteObject =
      route.path !== undefined && route.path !== '*' ? { ...route, caseSensitive: true } : route
    if (!next.children) return next
    const children = withRouteDefaults(next.children)
    return {
      ...next,
      children:
        next.path === undefined || hasIndexRoute(children)
          ? children
          : [{ index: true, Component: ConsoleNotFound }, ...children],
    }
  })
}

export const appRoutes: RouteObject[] = withRouteDefaults([
  {
    path: '/',
    ...systemFeaturesLoader,
    Component: RootLayout,
    ErrorBoundary: RootErrorBoundary,
    HydrateFallback: RootHydrateFallback,
    children: [
      {
        Component: CanonicalPathOutlet,
        ErrorBoundary: AppRouteErrorBoundary,
        children: rootChildren,
      },
    ],
  },
])

export function createAppRouter() {
  captureOAuthRegistrationSignal()
  setPreloadableRoutes(appRoutes)
  return createBrowserRouter(appRoutes, {
    basename: env.NEXT_PUBLIC_BASE_PATH || '/',
  })
}
