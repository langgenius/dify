import type { AppDetailWithSite } from '@dify/contracts/api/console/apps/types.gen'
import { QueryClient, useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { screen } from '@testing-library/react'
import { Suspense } from 'react'
import { MemoryRouter, Route, Routes } from 'react-router'
import { consoleQuery } from '@/service/console'
import { createHttpError } from '@/service/http-error'
import { renderWithConsoleQuery } from '@/test/console/query-data'
import { createAppDetailFixture } from '@/test/fixtures/app'
import { AppACLPermission } from '@/utils/permission'
import AppDetailLayout from '../layout'

const mocks = vi.hoisted(() => ({
  getApp: vi.fn(),
  pathname: '/app/app-1/workflow',
  usePathname: vi.fn(),
}))

vi.mock('react-router', async (importOriginal) => {
  const { createRouterMock } = await import('@/test/router-mock')
  return createRouterMock(await importOriginal<typeof import('react-router')>(), {
    pathname: () => mocks.usePathname(),
    params: () => ({ appId: 'app-1' }),
  })
})

vi.mock('@/service/console', async (importOriginal) => {
  const actual = await importOriginal<typeof import('@/service/console')>()
  const { withConsoleResponses } = await import('@/test/console/service-responses')
  return {
    ...actual,
    consoleQuery: withConsoleResponses(actual.consoleQuery, {
      'apps.byAppId.get': mocks.getApp,
    }),
  }
})

const createClientQueryClient = () =>
  new QueryClient({
    defaultOptions: {
      queries: {
        retry: false,
        staleTime: 1000 * 60 * 5,
      },
    },
  })

const createAppDetail = (overrides: Partial<AppDetailWithSite> = {}) =>
  createAppDetailFixture({
    id: 'app-1',
    name: 'Demo App',
    mode: 'workflow',
    permission_keys: [AppACLPermission.ViewLayout, AppACLPermission.Monitor],
    workflow: { id: 'workflow-1', type: 'workflow', created_at: 1, updated_at: 1 },
    ...overrides,
  })

describe('AppDetailLayout (SPA)', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    document.title = ''
    mocks.pathname = '/app/app-1/workflow'
    mocks.usePathname.mockImplementation(() => mocks.pathname)
    mocks.getApp.mockResolvedValue(createAppDetail())
  })

  it('fetches app detail once on the client and shares cache between sidebar and child routes', async () => {
    function SidebarProbe() {
      const { data } = useQuery(
        consoleQuery.apps.byAppId.get.queryOptions({
          input: { params: { app_id: 'app-1' } },
        }),
      )
      return <div>{data ? `Sidebar: ${data.name}` : 'Sidebar loading'}</div>
    }

    function AppChild() {
      const { data } = useSuspenseQuery(
        consoleQuery.apps.byAppId.get.queryOptions({
          input: { params: { app_id: 'app-1' } },
        }),
      )
      return <div>{data.name} child</div>
    }

    renderWithConsoleQuery(
      <>
        <SidebarProbe />
        <AppDetailLayout>
          <Suspense fallback={<div>Child loading</div>}>
            <AppChild />
          </Suspense>
        </AppDetailLayout>
      </>,
      {
        queryClient: createClientQueryClient(),
        currentWorkspace: { id: 'workspace-1' },
        accountProfile: { id: 'user-1' },
        workspacePermissionKeys: [],
        systemFeatures: { rbac_enabled: true },
      },
    )

    expect(await screen.findByText('Demo App child')).toBeInTheDocument()
    expect(screen.getByText('Sidebar: Demo App')).toBeInTheDocument()
    expect(mocks.getApp).toHaveBeenCalledTimes(1)
  })

  it('redirects to /apps when client fetch returns 404', async () => {
    mocks.getApp.mockRejectedValue(createHttpError(new Response(null, { status: 404 })))

    renderWithConsoleQuery(
      <MemoryRouter initialEntries={['/app/app-1/workflow']}>
        <Routes>
          <Route path="/apps" element={<div>Studio list</div>} />
          <Route
            path="/app/:appId/workflow"
            element={
              <AppDetailLayout>
                <div>App page content</div>
              </AppDetailLayout>
            }
          />
        </Routes>
      </MemoryRouter>,
      {
        queryClient: createClientQueryClient(),
        currentWorkspace: { id: 'workspace-1' },
        accountProfile: { id: 'user-1' },
        workspacePermissionKeys: [],
        systemFeatures: { rbac_enabled: true },
      },
    )

    expect(await screen.findByText('Studio list')).toBeInTheDocument()
    expect(screen.queryByText('App page content')).not.toBeInTheDocument()
  })
})
