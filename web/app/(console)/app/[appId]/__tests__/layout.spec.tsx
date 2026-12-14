import type { AppDetailWithSite } from '@dify/contracts/api/console/apps/types.gen'
import type { DehydratedState } from '@tanstack/react-query'
import type { ReactElement } from 'react'
import { environmentManager, QueryClient, useQuery, useSuspenseQuery } from '@tanstack/react-query'
import { act, screen, waitFor } from '@testing-library/react'
import { Suspense } from 'react'
import AppDetailSidebarLayout from '@/app/(console)/@detailSidebar/app/[appId]/layout'
import { consoleQuery } from '@/service/console'
import { createHttpError } from '@/service/http-error'
import { renderWithConsoleQuery } from '@/test/console/query-data'
import { createAppDetailFixture, createAppSiteFixture } from '@/test/fixtures/app'
import { AppACLPermission } from '@/utils/permission'
import AppDetailLayout from '../layout'

const mocks = vi.hoisted(() => ({
  getApp: vi.fn(),
  resolveServerApiUrl: vi.fn(),
  pathname: '/app/app-1/workflow',
  usePathname: vi.fn(),
  // Like Next.js, a redirect stops rendering the current route.
  redirect: vi.fn((): never => {
    // oxlint-disable-next-line typescript/only-throw-error -- Mocked redirect throws a pending Promise so Suspense absorbs it without hitting an error boundary.
    throw new Promise(() => {})
  }),
}))

// boundary: Next.js navigation hooks and redirect are provided by the App Router runtime.
vi.mock('@/next/navigation', () => ({
  usePathname: () => mocks.usePathname(),
  redirect: mocks.redirect,
}))

// boundary: Server-only API URL resolution reads server runtime configuration.
vi.mock('@/service/console/server', () => ({
  resolveServerConsoleApiUrl: (...args: unknown[]) => mocks.resolveServerApiUrl(...args),
}))

// boundary: Isolate Console network transport while preserving generated query keys and policies.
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

const clients: QueryClient[] = []
const spyOnServerEnvironment = () => vi.spyOn(environmentManager, 'isServer').mockReturnValue(true)
let isServerSpy: ReturnType<typeof spyOnServerEnvironment>

const createClientQueryClient = () => {
  const client = new QueryClient({
    defaultOptions: {
      queries: {
        retry: false,
        staleTime: 1000 * 60 * 5,
      },
    },
  })
  clients.push(client)
  return client
}

const createAppDetail = (overrides: Partial<AppDetailWithSite> = {}) =>
  createAppDetailFixture({
    id: 'app-1',
    name: 'Demo App',
    mode: 'workflow',
    permission_keys: [AppACLPermission.ViewLayout, AppACLPermission.Monitor],
    workflow: { id: 'workflow-1', type: 'workflow', created_at: 1, updated_at: 1 },
    ...overrides,
  })

const stateOf = (element: ReactElement) =>
  (element as ReactElement<{ state: DehydratedState }>).props.state

const renderHydrated = (element: ReactElement) =>
  renderWithConsoleQuery(element, {
    queryClient: createClientQueryClient(),
    currentWorkspace: { id: 'workspace-1' },
    accountProfile: { id: 'user-1' },
    workspacePermissionKeys: [],
    systemFeatures: { rbac_enabled: true },
  })

describe('AppDetailLayout (RSC hydration)', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    document.title = ''
    mocks.pathname = '/app/app-1/workflow'
    mocks.usePathname.mockImplementation(() => mocks.pathname)
    mocks.resolveServerApiUrl.mockImplementation(
      (path: string) => `https://console.example.com/console/api${path}`,
    )
    mocks.getApp.mockResolvedValue(createAppDetail())
    isServerSpy = spyOnServerEnvironment()
  })

  afterEach(() => {
    isServerSpy.mockRestore()
    clients.splice(0).forEach((client) => client.clear())
  })

  it('hydrates app detail on the server and mounts child routes immediately without loading flash or duplicate fetch', async () => {
    const appDetail = createAppDetail()
    mocks.getApp.mockResolvedValue(appDetail)

    function AppChild() {
      const { data } = useSuspenseQuery(
        consoleQuery.apps.byAppId.get.queryOptions({
          input: { params: { app_id: 'app-1' } },
        }),
      )
      return <div>{data.name} child</div>
    }

    const element = (await AppDetailLayout({
      params: Promise.resolve({ appId: 'app-1' }),
      children: (
        <Suspense fallback={<div>Child loading</div>}>
          <AppChild />
        </Suspense>
      ),
    })) as ReactElement

    expect(mocks.resolveServerApiUrl).toHaveBeenCalledWith('/apps/app-1')
    expect(mocks.getApp).toHaveBeenCalledTimes(1)

    const expectedQueryKey = consoleQuery.apps.byAppId.get.queryKey({
      input: { params: { app_id: 'app-1' } },
    })
    const clientOptionsQueryKey = consoleQuery.apps.byAppId.get.queryOptions({
      input: { params: { app_id: 'app-1' } },
    }).queryKey
    expect(expectedQueryKey).toEqual(clientOptionsQueryKey)

    const dehydratedState = stateOf(element)
    expect(dehydratedState.queries).toHaveLength(1)
    expect(dehydratedState.queries[0]?.queryKey).toEqual(expectedQueryKey)
    expect(dehydratedState.queries[0]?.state.data).toEqual(appDetail)

    isServerSpy.mockReturnValue(false)
    renderHydrated(element)

    expect(screen.getByText('Demo App child')).toBeInTheDocument()
    expect(screen.queryByRole('progressbar', { name: 'common.loading' })).not.toBeInTheDocument()
    expect(screen.queryByText('Child loading')).not.toBeInTheDocument()
    expect(mocks.redirect).not.toHaveBeenCalled()
    expect(mocks.getApp).toHaveBeenCalledTimes(1)

    await act(async () => {})
    expect(mocks.getApp).toHaveBeenCalledTimes(1)
  })

  it('hydrates both the detail sidebar and main layout without loading flash or client refetch when composed together', async () => {
    const appDetail = createAppDetail()
    mocks.getApp.mockResolvedValue(appDetail)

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

    const sidebarElement = (await AppDetailSidebarLayout({
      params: Promise.resolve({ appId: 'app-1' }),
      children: <SidebarProbe />,
    })) as ReactElement
    const detailElement = (await AppDetailLayout({
      params: Promise.resolve({ appId: 'app-1' }),
      children: (
        <Suspense fallback={<div>Child loading</div>}>
          <AppChild />
        </Suspense>
      ),
    })) as ReactElement

    const serverFetchCount = mocks.getApp.mock.calls.length
    expect(stateOf(sidebarElement).queries[0]?.queryKey).toEqual(
      stateOf(detailElement).queries[0]?.queryKey,
    )

    isServerSpy.mockReturnValue(false)
    renderHydrated(
      <>
        {sidebarElement}
        {detailElement}
      </>,
    )

    expect(screen.getByText('Sidebar: Demo App')).toBeInTheDocument()
    expect(screen.getByText('Demo App child')).toBeInTheDocument()
    expect(screen.queryByText('Sidebar loading')).not.toBeInTheDocument()
    expect(screen.queryByRole('progressbar', { name: 'common.loading' })).not.toBeInTheDocument()
    expect(screen.queryByText('Child loading')).not.toBeInTheDocument()
    expect(mocks.getApp).toHaveBeenCalledTimes(serverFetchCount)

    await act(async () => {})
    expect(mocks.getApp).toHaveBeenCalledTimes(serverFetchCount)
  })

  it('uses a fresh server QueryClient per request so failed requests never leak cached app data', async () => {
    const first = (await AppDetailLayout({
      params: Promise.resolve({ appId: 'app-1' }),
      children: <div>App page content</div>,
    })) as ReactElement
    expect(stateOf(first).queries).toHaveLength(1)

    mocks.getApp.mockRejectedValue(createHttpError(new Response(null, { status: 500 })))
    const second = (await AppDetailLayout({
      params: Promise.resolve({ appId: 'app-1' }),
      children: <div>App page content</div>,
    })) as ReactElement

    expect(stateOf(second).queries).toEqual([])
  })

  it('falls back to client-side 404 redirect without failing SSR when server fetch returns 404', async () => {
    mocks.getApp.mockRejectedValue(createHttpError(new Response(null, { status: 404 })))

    const element = (await AppDetailLayout({
      params: Promise.resolve({ appId: 'app-1' }),
      children: <div>App page content</div>,
    })) as ReactElement

    expect(mocks.getApp).toHaveBeenCalledTimes(1)
    expect(stateOf(element).queries).toEqual([])
    expect(mocks.redirect).not.toHaveBeenCalled()

    isServerSpy.mockReturnValue(false)
    renderHydrated(element)

    await waitFor(() => {
      expect(mocks.redirect).toHaveBeenCalledWith('/apps')
    })
    expect(screen.queryByText('App page content')).not.toBeInTheDocument()
  })

  it('recovers on the client without retrying on the server when server fetch returns 500', async () => {
    mocks.getApp
      .mockRejectedValueOnce(createHttpError(new Response(null, { status: 500 })))
      .mockResolvedValueOnce(createAppDetail())

    const element = (await AppDetailLayout({
      params: Promise.resolve({ appId: 'app-1' }),
      children: <div>App page content</div>,
    })) as ReactElement

    expect(mocks.getApp).toHaveBeenCalledTimes(1)
    expect(stateOf(element).queries).toEqual([])

    isServerSpy.mockReturnValue(false)
    renderHydrated(element)

    expect(screen.getByRole('progressbar', { name: 'common.loading' })).toBeInTheDocument()
    expect(await screen.findByText('App page content')).toBeInTheDocument()
    expect(mocks.getApp).toHaveBeenCalledTimes(2)
  })

  it.each([
    ['http://api:5001/v1', 'http://api:5001'],
    ['https://service.example.test/v1', 'http://api:5001'],
    ['http://api:5001/v1', 'https://apps.example.test'],
  ])(
    'refetches app detail in the browser when %s or %s uses the SSR origin',
    async (apiUrl, webUrl) => {
      mocks.resolveServerApiUrl.mockReturnValue('http://api:5001/console/api/apps/app-1')
      mocks.getApp.mockResolvedValueOnce(
        createAppDetail({
          api_base_url: apiUrl,
          site: createAppSiteFixture({ app_base_url: webUrl }),
        }),
      )

      const element = (await AppDetailLayout({
        params: Promise.resolve({ appId: 'app-1' }),
        children: <div>App page content</div>,
      })) as ReactElement

      expect(stateOf(element).queries).toEqual([])
      isServerSpy.mockReturnValue(false)
      renderHydrated(element)
      expect(await screen.findByText('App page content')).toBeInTheDocument()
      expect(mocks.getApp).toHaveBeenCalledTimes(2)
    },
  )

  it('renders cleanly and falls back to client fetching when the server console API URL is unavailable', async () => {
    mocks.resolveServerApiUrl.mockReturnValue(null)

    const element = (await AppDetailLayout({
      params: Promise.resolve({ appId: 'app-1' }),
      children: <div>App page content</div>,
    })) as ReactElement

    expect(mocks.getApp).not.toHaveBeenCalled()
    expect(stateOf(element).queries).toEqual([])

    isServerSpy.mockReturnValue(false)
    renderHydrated(element)

    expect(screen.getByRole('progressbar', { name: 'common.loading' })).toBeInTheDocument()
    expect(await screen.findByText('App page content')).toBeInTheDocument()
    expect(mocks.getApp).toHaveBeenCalledTimes(1)
  })
})
