import type { RouteObject } from 'react-router'
import { createBrowserRouter, Navigate } from 'react-router'
import { env } from '@/env'
import {
  AgentDetailSidebarSlot,
  AppDetailSidebarSlot,
  DatasetDetailSidebarSlot,
  ExternalAgentDetailSidebarSlot,
  SnippetDetailSidebarSlot,
} from './(console)/detail-sidebar-slots'
import ConsoleNotFound from './(console)/not-found'
import RootLayout from './layout'
import {
  ConsoleErrorBoundary,
  ConsoleRouteShell,
  RootErrorBoundary,
  RootHydrateFallback,
} from './router-helpers'
import { lazyLayout, lazyPage } from './router-lazy'

const appRoutes: RouteObject[] = [
  {
    path: '/',
    Component: RootLayout,
    ErrorBoundary: RootErrorBoundary,
    HydrateFallback: RootHydrateFallback,
    children: [
      {
        path: 'explore/apps',
        element: <Navigate to="/" replace />,
      },
      {
        path: 'webapp-unavailable',
        ...lazyPage(() => import('./webapp-unavailable/page')),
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
        ...lazyLayout(() => import('./(auth)/layout'), { routeGroup: '(auth)' }),
        children: [
          {
            path: 'account/knowledge-agent/authorize',
            ...lazyPage(() => import('./(auth)/account/knowledge-agent/authorize/page')),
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
            ...lazyPage(() => import('./(auth)/forgot-password/page')),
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
        Component: ConsoleRouteShell,
        ErrorBoundary: ConsoleErrorBoundary,
        handle: { routeGroup: '(console)' },
        children: [
          {
            index: true,
            ...lazyPage(() => import('./(console)/page')),
          },
          {
            path: 'apps',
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
            ...lazyPage(() => import('./(console)/explore/installed/[appId]/page')),
          },
          {
            path: 'installed/:appId',
            ...lazyPage(() => import('./(console)/installed/[appId]/page')),
          },
          {
            path: 'plugins',
            ...lazyPage(() => import('./(console)/plugins/page')),
          },
          {
            path: 'published-apps',
            ...lazyPage(() => import('./(console)/published-apps/page')),
          },
          {
            path: 'skills',
            ...lazyPage(() => import('./(console)/skills/page')),
          },
          {
            path: 'skills/:skillId',
            ...lazyPage(() => import('./(console)/skills/[skillId]/page')),
          },
          {
            path: 'tools',
            ...lazyPage(() => import('./(console)/tools/page')),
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
                handle: { detailSidebar: SnippetDetailSidebarSlot },
                children: [
                  {
                    index: true,
                    ...lazyPage(() => import('./(console)/snippets/[snippetId]/page')),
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
            ...lazyLayout(() => import('./(console)/app/[appId]/layout'), {
              detailSidebar: AppDetailSidebarSlot,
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
                ...lazyPage(() => import('./(console)/agents/page')),
              },
              {
                path: ':agentId',
                ...lazyLayout(() => import('./(console)/agents/[agentId]/layout')),
                children: [
                  {
                    index: true,
                    ...lazyPage(() => import('./(console)/agents/[agentId]/page'), {
                      detailSidebar: AgentDetailSidebarSlot,
                    }),
                  },
                  {
                    path: 'access',
                    ...lazyPage(() => import('./(console)/agents/[agentId]/access/page'), {
                      detailSidebar: AgentDetailSidebarSlot,
                    }),
                  },
                  {
                    path: 'access-config',
                    ...lazyPage(() => import('./(console)/agents/[agentId]/access-config/page')),
                  },
                  {
                    path: 'configure',
                    ...lazyPage(() => import('./(console)/agents/[agentId]/configure/page'), {
                      detailSidebar: AgentDetailSidebarSlot,
                    }),
                  },
                  {
                    path: 'evaluation',
                    ...lazyPage(() => import('./(console)/agents/[agentId]/evaluation/page'), {
                      detailSidebar: AgentDetailSidebarSlot,
                    }),
                  },
                  {
                    path: 'logs',
                    ...lazyPage(() => import('./(console)/agents/[agentId]/logs/page'), {
                      detailSidebar: AgentDetailSidebarSlot,
                    }),
                  },
                  {
                    path: 'monitoring',
                    ...lazyPage(() => import('./(console)/agents/[agentId]/monitoring/page'), {
                      detailSidebar: AgentDetailSidebarSlot,
                    }),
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
                  detailSidebar: ExternalAgentDetailSidebarSlot,
                }),
              },
              {
                path: ':agentId/overview',
                ...lazyPage(() => import('./(console)/external-agent/[agentId]/overview/page'), {
                  detailSidebar: ExternalAgentDetailSidebarSlot,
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
                    ...lazyLayout(
                      () => import('./(console)/datasets/new/[knowledgeSpaceId]/layout'),
                    ),
                    children: [
                      {
                        index: true,
                        ...lazyPage(
                          () => import('./(console)/datasets/new/[knowledgeSpaceId]/page'),
                        ),
                      },
                      {
                        path: 'documents',
                        ...lazyPage(
                          () =>
                            import('./(console)/datasets/new/[knowledgeSpaceId]/documents/page'),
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
                          () =>
                            import('./(console)/datasets/new/[knowledgeSpaceId]/retrieval/page'),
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
                          () =>
                            import('./(console)/datasets/new/[knowledgeSpaceId]/sources/new/page'),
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
                ...lazyLayout(() => import('./(console)/datasets/[datasetId]/layout'), {
                  detailSidebar: DatasetDetailSidebarSlot,
                }),
                children: [
                  {
                    path: 'access-config',
                    ...lazyPage(
                      () => import('./(console)/datasets/[datasetId]/access-config/page'),
                    ),
                  },
                  {
                    path: 'api',
                    ...lazyPage(() => import('./(console)/datasets/[datasetId]/api/page')),
                  },
                  {
                    path: 'documents',
                    ...lazyPage(() => import('./(console)/datasets/[datasetId]/documents/page')),
                  },
                  {
                    path: 'documents/create',
                    ...lazyPage(
                      () => import('./(console)/datasets/[datasetId]/documents/create/page'),
                    ),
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
        ],
      },
    ],
  },
]

export function createAppRouter() {
  return createBrowserRouter(appRoutes, {
    basename: env.NEXT_PUBLIC_BASE_PATH || '/',
  })
}
