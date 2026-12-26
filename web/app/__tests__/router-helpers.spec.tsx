import type { RouteObject } from 'react-router'
import type { RouteHandle } from '../route-handle'
import { act, render, screen, waitFor } from '@testing-library/react'
import { useState } from 'react'
import {
  createBrowserRouter,
  createMemoryRouter,
  Link,
  matchRoutes,
  Navigate,
  RouterProvider,
  useLocation,
  useNavigate,
  useParams,
  useSearchParams,
} from 'react-router'
import { shouldHideMainNavigation } from '@/app/components/main-nav/routes'
import { AgentDetailSidebar } from '@/features/agent-v2/agent-detail/detail-sidebar'
import { getRootI18n } from '@/i18n/instance'
import { resolveStartupShell } from '@/server/startup-shell'
import ConsoleNotFound from '../(console)/not-found'
import { I18nProvider } from '../components/provider/i18n'
import { ConsoleErrorBoundary } from '../console-route'
import { TanStackQueryProvider } from '../query-provider'
import { appRoutes } from '../router'
import {
  AppRouteErrorBoundary,
  CanonicalPathOutlet,
  RootErrorBoundary,
  RoutePage,
} from '../router-helpers'

describe('RoutePage & Console detailSidebar routing', () => {
  it('remounts the page when route params change, but preserves state on query changes', async () => {
    function DocumentPage() {
      const { documentId } = useParams<{ documentId: string }>()
      const [searchParams] = useSearchParams()
      const [chunkFilter, setChunkFilter] = useState(`initial-${documentId}`)

      return (
        <div>
          <span data-testid="doc-id">{documentId}</span>
          <span data-testid="page-query">{searchParams.get('page') ?? '1'}</span>
          <span data-testid="filter-state">{chunkFilter}</span>
          <button type="button" onClick={() => setChunkFilter('dirty-filter')}>
            Dirty
          </button>
        </div>
      )
    }

    const router = createMemoryRouter(
      [
        {
          path: '/datasets/:datasetId/documents/:documentId',
          element: <RoutePage component={DocumentPage} />,
        },
      ],
      { initialEntries: ['/datasets/ds-1/documents/doc-1?page=1'] },
    )

    render(<RouterProvider router={router} />)

    expect(screen.getByTestId('doc-id')).toHaveTextContent('doc-1')
    expect(screen.getByTestId('filter-state')).toHaveTextContent('initial-doc-1')

    await act(async () => {
      screen.getByRole('button', { name: 'Dirty' }).click()
    })
    expect(screen.getByTestId('filter-state')).toHaveTextContent('dirty-filter')

    // Query-only change keeps the same document page mounted.
    await act(async () => {
      await router.navigate('/datasets/ds-1/documents/doc-1?page=2')
    })
    expect(screen.getByTestId('page-query')).toHaveTextContent('2')
    expect(screen.getByTestId('filter-state')).toHaveTextContent('dirty-filter')

    // Route parameter change remounts the page subtree and resets local state.
    await act(async () => {
      await router.navigate('/datasets/ds-1/documents/doc-2')
    })
    expect(screen.getByTestId('doc-id')).toHaveTextContent('doc-2')
    expect(screen.getByTestId('filter-state')).toHaveTextContent('initial-doc-2')
  })

  it('registers AgentDetailSidebarSlot for all /agents/:agentId/* sections including access-config', async () => {
    for (const section of [
      '',
      '/configure',
      '/access',
      '/access-config',
      '/evaluation',
      '/logs',
      '/monitoring',
    ]) {
      const matches = matchRoutes(appRoutes, `/agents/agent-1${section}`)
      expect(matches).not.toBeNull()

      const agentLayoutMatch = matches?.find((m) => m.route.path === ':agentId')
      expect(agentLayoutMatch).toBeDefined()

      const loaded =
        typeof agentLayoutMatch?.route.lazy === 'function'
          ? await agentLayoutMatch.route.lazy()
          : undefined
      const handle = (
        loaded && 'handle' in loaded ? loaded.handle : agentLayoutMatch?.route.handle
      ) as RouteHandle | undefined
      expect(handle?.detailSidebar).toBe(AgentDetailSidebar)
    }
  })

  it.each([
    ['ConsoleErrorBoundary', ConsoleErrorBoundary, true],
    ['AppRouteErrorBoundary', AppRouteErrorBoundary, true],
    ['RootErrorBoundary', RootErrorBoundary, false],
  ] as const)(
    'resets React Router render error boundary on retry in %s without loaders',
    async (_name, BoundaryComponent, wrapWithProviders) => {
      const errorSpy = vi.spyOn(console, 'error').mockImplementation(() => {})
      let shouldThrow = true

      function FlakyRoute() {
        if (shouldThrow) {
          throw new Error('Transient render failure')
        }
        return <main>Recovered route content</main>
      }

      const originalUrl = window.location.href
      window.history.replaceState(null, '', '/apps?tab=all#list')
      const router = createBrowserRouter([
        {
          path: '/apps',
          Component: FlakyRoute,
          ErrorBoundary: BoundaryComponent,
        },
      ])

      try {
        const tree = <RouterProvider router={router} />
        render(
          wrapWithProviders ? (
            <TanStackQueryProvider>
              <I18nProvider i18n={getRootI18n()}>{tree}</I18nProvider>
            </TanStackQueryProvider>
          ) : (
            tree
          ),
        )

        const retryButton = await screen.findByRole('button')
        shouldThrow = false

        await act(async () => {
          retryButton.click()
        })

        await waitFor(() => {
          expect(screen.getByRole('main')).toHaveTextContent('Recovered route content')
        })
        expect(router.state.location.pathname).toBe('/apps')
        expect(router.state.location.search).toBe('?tab=all')
        expect(router.state.location.hash).toBe('#list')
      } finally {
        router.dispose()
        window.history.replaceState(null, '', originalUrl)
        errorSpy.mockRestore()
      }
    },
  )

  it('catches console page errors below the console layout', async () => {
    const matches = matchRoutes(appRoutes, '/apps') ?? []
    const layoutIndex = matches.findIndex(
      ({ route }) => (route.handle as RouteHandle | undefined)?.routeGroup === '(console)',
    )
    const layoutRoute = matches[layoutIndex]?.route
    const boundaryRoute = matches[layoutIndex + 1]?.route

    const loadRoute = async (route: typeof layoutRoute) =>
      typeof route?.lazy === 'function' ? route.lazy() : undefined
    const layout = await loadRoute(layoutRoute)
    const boundary = await loadRoute(boundaryRoute)
    expect(layout).toHaveProperty('Component')
    expect(layout).not.toHaveProperty('ErrorBoundary')
    expect(boundary).toMatchObject({ ErrorBoundary: ConsoleErrorBoundary })
  })

  it.each([
    { pathname: '/app/app-1', found: false },
    { pathname: '/datasets/dataset-1', found: false },
    { pathname: '/datasets/new', found: false },
    { pathname: '/external-agent', found: false },
    { pathname: '/education', found: false },
    { pathname: '/agents/agent-1', found: true },
    { pathname: '/integrations', found: true },
    { pathname: '/apps', found: true },
  ])('resolves $pathname to a page: $found', ({ pathname, found }) => {
    const leaf = matchRoutes(appRoutes, pathname)?.at(-1)?.route
    expect(leaf).toBeDefined()
    expect(leaf?.Component !== ConsoleNotFound).toBe(found)
    expect(leaf?.children).toBeUndefined()
  })

  it('matches consent and application routes case-sensitively', () => {
    for (const [canonicalPath, mixedCasePath] of [
      ['/device', '/Device'],
      ['/account/mcp/authorize', '/account/MCP/authorize'],
      ['/account/oauth/authorize', '/Account/OAuth/Authorize'],
      ['/account/knowledge-agent/authorize', '/account/Knowledge-Agent/authorize'],
    ] as const) {
      const canonicalMatches = matchRoutes(appRoutes, canonicalPath)
      expect(canonicalMatches).not.toBeNull()
      expect(canonicalMatches?.at(-1)?.route.path).not.toBe('*')

      const mixedCaseMatches = matchRoutes(appRoutes, mixedCasePath)
      expect(mixedCaseMatches?.at(-1)?.route.path).toBe('*')
    }
  })

  it('preserves query parameters and hash when redirecting /explore/apps to /', async () => {
    const exploreMatches = matchRoutes(appRoutes, '/explore/apps')
    const ExploreRedirectComponent = exploreMatches?.at(-1)?.route.Component
    expect(ExploreRedirectComponent).toBeDefined()

    const router = createMemoryRouter(
      [
        {
          path: '/',
          element: <main>Home</main>,
        },
        {
          path: '/explore/apps',
          Component: ExploreRedirectComponent,
        },
      ],
      { initialEntries: ['/explore/apps?pricing=open#plans'] },
    )

    render(<RouterProvider router={router} />)

    await waitFor(() => {
      expect(screen.getByRole('main')).toHaveTextContent('Home')
    })
    expect(router.state.location.pathname).toBe('/')
    expect(router.state.location.search).toBe('?pricing=open')
    expect(router.state.location.hash).toBe('#plans')
  })

  it('preserves logical routes matching the configured basename across Link, useNavigate, and Navigate', async () => {
    const errorSpy = vi.spyOn(console, 'error').mockImplementation(() => {})
    document.documentElement.dataset.basePath = '/datasets'
    try {
      function HomeNav() {
        const navigate = useNavigate()
        return (
          <div>
            <main>Home</main>
            <Link to="/datasets">Knowledge</Link>
            <button type="button" onClick={() => void navigate('/datasets/ds-42/documents')}>
              OpenDatasetDocs
            </button>
          </div>
        )
      }

      function RedirectToDatasets() {
        return <Navigate to="/datasets" replace />
      }

      const router = createMemoryRouter(
        [
          {
            ErrorBoundary: AppRouteErrorBoundary,
            children: [
              {
                path: '/',
                Component: HomeNav,
              },
              {
                path: '/datasets',
                element: (
                  <div>
                    <main>Knowledge List</main>
                    <Link to="/">BackHome</Link>
                    <Link to="/datasets/new">LegacyNew</Link>
                  </div>
                ),
              },
              {
                path: '/datasets/new',
                Component: RedirectToDatasets,
              },
              {
                path: '/datasets/:datasetId/documents',
                element: <main>Dataset Documents</main>,
              },
            ],
          },
        ],
        {
          basename: '/datasets',
          initialEntries: ['/datasets/'],
        },
      )

      render(<RouterProvider router={router} />)

      const knowledgeLink = screen.getByRole('link', { name: 'Knowledge' })
      expect(knowledgeLink).toHaveAttribute('href', '/datasets/datasets')

      await act(async () => {
        knowledgeLink.click()
      })
      expect(screen.getByRole('main')).toHaveTextContent('Knowledge List')

      await act(async () => {
        screen.getByRole('link', { name: 'BackHome' }).click()
      })
      expect(screen.getByRole('main')).toHaveTextContent('Home')

      await act(async () => {
        screen.getByRole('button', { name: 'OpenDatasetDocs' }).click()
      })
      expect(screen.getByRole('main')).toHaveTextContent('Dataset Documents')

      await act(async () => {
        await router.navigate('/datasets/new')
      })
      await waitFor(() => {
        expect(screen.getByRole('main')).toHaveTextContent('Knowledge List')
      })
    } finally {
      delete document.documentElement.dataset.basePath
      errorSpy.mockRestore()
    }
  })

  it('normalizes trailing slashes during initial route load and client navigation', async () => {
    function WorkflowPage() {
      const { pathname } = useLocation()
      const [searchParams] = useSearchParams()
      return (
        <div>
          <span data-testid="pathname">{pathname}</span>
          <span data-testid="ends-workflow">{String(pathname.endsWith('/workflow'))}</span>
          <span data-testid="debug-param">{searchParams.get('debug') ?? ''}</span>
        </div>
      )
    }

    function HomePage() {
      const navigate = useNavigate()
      return (
        <div>
          <Link to="/app/app-1/workflow/?debug=link">OpenWorkflowLink</Link>
          <button
            type="button"
            onClick={() => void navigate('/app/app-2/workflow/?debug=router#canvas')}
          >
            PushWorkflow
          </button>
        </div>
      )
    }

    const router = createMemoryRouter(
      [
        {
          path: '/',
          Component: HomePage,
        },
        {
          Component: CanonicalPathOutlet,
          children: [{ path: '/app/:appId/workflow', Component: WorkflowPage }],
        },
      ],
      { initialEntries: ['/app/app-init/workflow/?debug=initial'] },
    )

    render(<RouterProvider router={router} />)

    await waitFor(() => {
      expect(screen.getByTestId('pathname')).toHaveTextContent('/app/app-init/workflow')
    })
    expect(screen.getByTestId('ends-workflow')).toHaveTextContent('true')
    expect(screen.getByTestId('debug-param')).toHaveTextContent('initial')

    await act(async () => {
      await router.navigate('/')
    })

    const workflowLink = screen.getByRole('link', { name: 'OpenWorkflowLink' })
    expect(workflowLink).toHaveAttribute('href', '/app/app-1/workflow/?debug=link')
    await act(async () => {
      workflowLink.click()
    })
    expect(screen.getByTestId('pathname')).toHaveTextContent('/app/app-1/workflow')
    expect(screen.getByTestId('ends-workflow')).toHaveTextContent('true')
    expect(screen.getByTestId('debug-param')).toHaveTextContent('link')

    await act(async () => {
      await router.navigate('/')
    })
    await act(async () => {
      screen.getByRole('button', { name: 'PushWorkflow' }).click()
    })
    expect(screen.getByTestId('pathname')).toHaveTextContent('/app/app-2/workflow')
    expect(screen.getByTestId('ends-workflow')).toHaveTextContent('true')
    expect(screen.getByTestId('debug-param')).toHaveTextContent('router')
    expect(router.state.location.hash).toBe('#canvas')
  })
})

describe('startup screen', () => {
  const headers = new Headers({ cookie: 'refresh_token=token' })

  const consoleRoute = appRoutes[0]!.children![0]!.children!.find(
    (route) => (route.handle as RouteHandle | undefined)?.routeGroup === '(console)',
  )!
  const listPaths = (routes: RouteObject[], parent = ''): string[] =>
    routes.flatMap((route) => {
      const path = route.path ? `${parent}/${route.path}` : parent
      return route.children ? listPaths(route.children, path) : [path || '/']
    })
  const toUrl = (path: string) => path.replace(/:\w+/g, 'id')
  const consolePaths = listPaths(consoleRoute.children!).filter((path) => path !== '/*')

  it.each(consolePaths)('is shown for %s if its layout has a navigation', (path) => {
    const url = toUrl(path)

    expect(resolveStartupShell(url, headers) !== undefined).toBe(!shouldHideMainNavigation(url))
  })

  it('is the sign-in card on every other page except these', () => {
    const otherRoutes = appRoutes[0]!.children![0]!.children!.filter(
      (route) => route !== consoleRoute,
    )
    const paths = listPaths(otherRoutes)
    const shellOf = (path: string) => resolveStartupShell(toUrl(path), headers)

    expect(paths.filter((path) => shellOf(path) && shellOf(path) !== 'auth')).toEqual([])
    expect(paths.filter((path) => !shellOf(path))).toEqual([
      '/explore/apps',
      '/webapp-unavailable',
      '/oauth-callback',
      '/account',
      '/chat/:token/migrate-conversations',
      '/education',
      '/education/apply',
      '/education/verify',
      '/connections',
      '/connections/:provider',
      '/my-account',
      '/my-apps',
      '/form/:token',
      '/form-v2/:token',
      '/human-input/:formToken',
      '/agent/:token',
      '/chat/:token',
      '/chatbot/:token',
      '/completion/:token',
      '/environment/chat/:token',
      '/environment/workflow/:token',
      '/workflow/:token',
    ])
  })
})
