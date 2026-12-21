import type { RouteHandle } from '@/next/navigation'
import { act, render, screen, waitFor } from '@testing-library/react'
import { useState } from 'react'
import { createMemoryRouter, matchRoutes, RouterProvider } from 'react-router'
import { AgentDetailSidebar } from '@/features/agent-v2/agent-detail/detail-sidebar'
import Link from '@/next/link'
import { redirect, useParams, usePathname, useRouter, useSearchParams } from '@/next/navigation'
import { I18nServerProvider } from '../components/provider/i18n-server'
import { TanStackQueryProvider } from '../query-provider'
import { appRoutes } from '../router'
import {
  AppRouteErrorBoundary,
  CanonicalPathGuard,
  ConsoleErrorBoundary,
  RootErrorBoundary,
  RoutePageAdapter,
} from '../router-helpers'

describe('RoutePageAdapter & Console detailSidebar routing', () => {
  it('remounts synchronous and asynchronous page subtrees when route params change, but preserves state on query changes', async () => {
    function SyncDocumentPage() {
      const { documentId } = useParams<{ documentId: string }>()
      const searchParams = useSearchParams()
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

    function AsyncInnerWidget({ initialDocId }: { initialDocId: string }) {
      const [localState, setLocalState] = useState(`async-${initialDocId}`)
      return (
        <div>
          <span data-testid="async-state">{localState}</span>
          <button type="button" onClick={() => setLocalState('dirty-async')}>
            DirtyAsync
          </button>
        </div>
      )
    }

    async function AsyncDocumentPage({
      params,
    }: {
      params?: Promise<Record<string, string | undefined>>
    }) {
      const resolved = (await params) ?? {}
      return <AsyncInnerWidget initialDocId={resolved.documentId ?? ''} />
    }

    const router = createMemoryRouter(
      [
        {
          path: '/datasets/:datasetId/documents/:documentId',
          element: <RoutePageAdapter component={SyncDocumentPage} />,
        },
        {
          path: '/async-docs/:documentId',
          element: (
            <RoutePageAdapter
              component={AsyncDocumentPage as Parameters<typeof RoutePageAdapter>[0]['component']}
            />
          ),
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

    // Asynchronous page subtree also remounts across route parameter changes.
    await act(async () => {
      await router.navigate('/async-docs/doc-a')
    })
    await waitFor(() => {
      expect(screen.getByTestId('async-state')).toHaveTextContent('async-doc-a')
    })
    await act(async () => {
      screen.getByRole('button', { name: 'DirtyAsync' }).click()
    })
    expect(screen.getByTestId('async-state')).toHaveTextContent('dirty-async')

    await act(async () => {
      await router.navigate('/async-docs/doc-b')
    })
    await waitFor(() => {
      expect(screen.getByTestId('async-state')).toHaveTextContent('async-doc-b')
    })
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

      const router = createMemoryRouter(
        [
          {
            path: '/apps',
            Component: FlakyRoute,
            ErrorBoundary: BoundaryComponent,
          },
        ],
        { initialEntries: ['/apps?tab=all#list'] },
      )

      try {
        const tree = <RouterProvider router={router} />
        render(
          wrapWithProviders ? (
            <TanStackQueryProvider>
              <I18nServerProvider>{tree}</I18nServerProvider>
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
        errorSpy.mockRestore()
      }
    },
  )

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

  it('preserves logical routes matching the configured basename across Link, router.push, and redirect()', async () => {
    const errorSpy = vi.spyOn(console, 'error').mockImplementation(() => {})
    document.documentElement.dataset.basePath = '/datasets'
    try {
      function HomeNav() {
        const nextRouter = useRouter()
        return (
          <div>
            <main>Home</main>
            <Link href="/datasets">Knowledge</Link>
            <button type="button" onClick={() => nextRouter.push('/datasets/ds-42/documents')}>
              OpenDatasetDocs
            </button>
          </div>
        )
      }

      function RedirectToDatasets(): never {
        redirect('/datasets')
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
                    <Link href="/">BackHome</Link>
                    <Link href="/datasets/new">LegacyNew</Link>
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
      const pathname = usePathname()
      const searchParams = useSearchParams()
      return (
        <div>
          <span data-testid="pathname">{pathname}</span>
          <span data-testid="ends-workflow">{String(pathname.endsWith('/workflow'))}</span>
          <span data-testid="debug-param">{searchParams.get('debug') ?? ''}</span>
        </div>
      )
    }

    function HomePage() {
      const nextRouter = useRouter()
      return (
        <div>
          <Link href="/app/app-1/workflow/?debug=link">OpenWorkflowLink</Link>
          <button
            type="button"
            onClick={() => nextRouter.push('/app/app-2/workflow/?debug=router#canvas')}
          >
            PushWorkflow
          </button>
        </div>
      )
    }

    const router = createMemoryRouter(
      [
        {
          Component: CanonicalPathGuard,
          children: [
            {
              path: '/',
              Component: HomePage,
            },
            {
              path: '/app/:appId/workflow',
              Component: WorkflowPage,
            },
          ],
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
    expect(workflowLink).toHaveAttribute('href', '/app/app-1/workflow?debug=link')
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
