import type { WebAppSiteResponse } from '@dify/contracts/api/web/types.gen'
import { QueryClient, QueryClientProvider, queryOptions, useQuery } from '@tanstack/react-query'
import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { ACCESS_TOKEN_LOCAL_STORAGE_NAME } from '@/config'
import { useWebAppStore } from '@/context/web-app-context'
import { consoleQuery } from '@/service/console'
import { webAppInfoQueryOptions } from '@/service/share-queries'
import { getWebAppAccessToken, setWebAppAccessToken } from '@/service/webapp-auth'
import { createSystemFeaturesFixture } from '@/test/console/system-features'
import AuthSessionBoundary from '../auth-session-boundary'

vi.mock('react-router', async (importOriginal) => {
  const { createRouterMock } = await import('@/test/router-mock')
  return createRouterMock(await importOriginal<typeof import('react-router')>(), {
    pathname: () => '/chat/app-code',
    searchParams: () => new URLSearchParams(),
  })
})

const profileKey = ['webapp', 'active-account'] as const
const connectionsKey = ['webapp', 'connections', 'configuration', 'app-code'] as const
const publicPermissionKey = [
  'access-control',
  'user-can-access-app',
  'app-id',
  true,
  false,
] as const
const installedPermissionKey = [
  'access-control',
  'user-can-access-app',
  'installed-app-id',
  true,
  true,
] as const
const otherAccessKey = ['access-control', 'whitelist', 'app-id'] as const
const consoleKey = ['console', 'account', 'profile'] as const

function AppContent() {
  const { data } = useQuery(
    queryOptions({
      queryKey: profileKey,
      queryFn: async ({ signal }) => {
        const response = await fetch('/auth-session-profile', {
          signal,
          headers: { Authorization: `Bearer ${getWebAppAccessToken()}` },
        })
        return response.text()
      },
      staleTime: Infinity,
    }),
  )
  return (
    <>
      <p>{data ?? 'Loading account'}</p>
      <label>
        Conversation draft
        <input defaultValue="" />
      </label>
    </>
  )
}

function SiteConsumer() {
  const { data } = useQuery(webAppInfoQueryOptions())
  return <output aria-label="End user">{data?.end_user_id ?? 'Loading site'}</output>
}

const createSiteResponse = (endUserId: string): WebAppSiteResponse => ({
  app_id: 'app-id',
  can_replace_logo: false,
  custom_config: null,
  enable_site: true,
  end_user_id: endUserId,
  mode: 'chat',
  plan: 'basic',
  site: {
    chat_color_theme_inverted: false,
    title: 'Chat App',
  },
})

describe('Web App account session boundary', () => {
  let queryClient: QueryClient

  beforeEach(() => {
    localStorage.clear()
    sessionStorage.clear()
    setWebAppAccessToken('A', 'end_user')
    queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  })

  afterEach(() => {
    queryClient.clear()
    vi.restoreAllMocks()
    localStorage.clear()
    sessionStorage.clear()
  })

  const renderApp = () =>
    render(
      <QueryClientProvider client={queryClient}>
        <AuthSessionBoundary>
          <AppContent />
        </AuthSessionBoundary>
      </QueryClientProvider>,
    )

  it('mounts children immediately on initial load without a blocking loading placeholder', () => {
    vi.spyOn(globalThis, 'fetch').mockReturnValue(new Promise<Response>(() => {}))

    renderApp()

    expect(screen.getByText('Loading account')).toBeInTheDocument()
    expect(screen.queryByRole('progressbar')).not.toBeInTheDocument()
  })

  it('replaces the old account draft and public App data before mounting the next account', async () => {
    const user = userEvent.setup()
    let resolveNextAccount!: (response: Response) => void
    const nextAccount = new Promise<Response>((resolve) => {
      resolveNextAccount = resolve
    })
    const fetch = vi
      .spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(new Response('Account A'))
      .mockReturnValueOnce(nextAccount)
    localStorage.setItem('session_id-app-code', 'anonymous-history-session')
    renderApp()
    await screen.findByText('Account A')
    await user.type(screen.getByRole('textbox', { name: 'Conversation draft' }), 'Private draft')
    queryClient.setQueryData(connectionsKey, { connection: 'Account A connection' })
    queryClient.setQueryData(publicPermissionKey, { result: true })
    queryClient.setQueryData(installedPermissionKey, { result: true })
    queryClient.setQueryData(otherAccessKey, ['Console whitelist'])
    queryClient.setQueryData(consoleKey, { name: 'Studio account' })
    useWebAppStore.setState({
      appInfo: {
        app_id: 'app-id',
        site: { title: 'Account A App' },
      } as ReturnType<typeof useWebAppStore.getState>['appInfo'],
      appParams: {} as ReturnType<typeof useWebAppStore.getState>['appParams'],
      appMeta: { tool_icons: {} },
    })

    act(() => setWebAppAccessToken('B', 'end_user'))

    expect(screen.getByRole('progressbar')).toBeInTheDocument()
    expect(screen.queryByText('Account A')).not.toBeInTheDocument()
    expect(screen.queryByRole('textbox', { name: 'Conversation draft' })).not.toBeInTheDocument()
    await waitFor(() => {
      expect(screen.getByRole('textbox', { name: 'Conversation draft' })).toHaveValue('')
    })
    expect(screen.queryByRole('progressbar')).not.toBeInTheDocument()
    expect(useWebAppStore.getState().appInfo).toBeNull()
    expect(useWebAppStore.getState().appParams).toBeNull()
    expect(useWebAppStore.getState().appMeta).toBeNull()
    expect(queryClient.getQueryData(connectionsKey)).toBeUndefined()
    expect(queryClient.getQueryData(publicPermissionKey)).toBeUndefined()
    expect(queryClient.getQueryData(profileKey)).toBeUndefined()
    expect(queryClient.getQueryData(installedPermissionKey)).toEqual({ result: true })
    expect(queryClient.getQueryData(otherAccessKey)).toEqual(['Console whitelist'])
    expect(queryClient.getQueryData(consoleKey)).toEqual({ name: 'Studio account' })
    expect(localStorage.getItem('session_id-app-code')).toBe('anonymous-history-session')
    await waitFor(() =>
      expect(fetch).toHaveBeenLastCalledWith(
        '/auth-session-profile',
        expect.objectContaining({ headers: { Authorization: 'Bearer B' } }),
      ),
    )

    await act(async () => resolveNextAccount(new Response('Account B')))
    expect(await screen.findByText('Account B')).toBeInTheDocument()
  })

  it('resets the current App when another tab changes the account proof', async () => {
    const user = userEvent.setup()
    vi.spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(new Response('Account A'))
      .mockResolvedValueOnce(new Response('Account B'))
    renderApp()
    await screen.findByText('Account A')
    await user.type(screen.getByRole('textbox', { name: 'Conversation draft' }), 'Private draft')

    act(() => {
      localStorage.setItem(ACCESS_TOKEN_LOCAL_STORAGE_NAME, 'B')
      window.dispatchEvent(
        new StorageEvent('storage', {
          key: ACCESS_TOKEN_LOCAL_STORAGE_NAME,
          oldValue: 'A',
          newValue: 'B',
          storageArea: localStorage,
        }),
      )
    })

    expect(await screen.findByText('Account B')).toBeInTheDocument()
    expect(screen.getByRole('textbox', { name: 'Conversation draft' })).toHaveValue('')
    expect(screen.queryByText('Account A')).not.toBeInTheDocument()
  })

  it('clears and isolates cached /site queries with end_user_id across a cross-tab account switch while keeping consoleQuery entries', async ({
    onTestFinished,
  }) => {
    const previousPath = window.location.pathname
    window.history.replaceState({}, '', '/chat/app-code')
    onTestFinished(() => window.history.replaceState({}, '', previousPath))

    // Match production getQueryClient() five-minute freshness window.
    const freshClient = new QueryClient({
      defaultOptions: { queries: { retry: false, staleTime: 5 * 60 * 1000 } },
    })
    onTestFinished(() => freshClient.clear())

    const systemFeaturesOptions = consoleQuery.systemFeatures.get.queryOptions()
    const systemFeatures = createSystemFeaturesFixture()
    freshClient.setQueryData(systemFeaturesOptions.queryKey, systemFeatures)

    const fetch = vi
      .spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(Response.json(createSiteResponse('end-user-a')))
      .mockResolvedValueOnce(Response.json(createSiteResponse('end-user-b')))

    render(
      <QueryClientProvider client={freshClient}>
        <AuthSessionBoundary>
          <SiteConsumer />
        </AuthSessionBoundary>
      </QueryClientProvider>,
    )

    await waitFor(() =>
      expect(screen.getByRole('status', { name: 'End user' })).toHaveTextContent('end-user-a'),
    )
    const accountASiteOptions = webAppInfoQueryOptions()
    expect(freshClient.getQueryData(accountASiteOptions.queryKey)?.end_user_id).toBe('end-user-a')

    act(() => {
      localStorage.setItem(ACCESS_TOKEN_LOCAL_STORAGE_NAME, 'B')
      window.dispatchEvent(
        new StorageEvent('storage', {
          key: ACCESS_TOKEN_LOCAL_STORAGE_NAME,
          oldValue: 'A',
          newValue: 'B',
          storageArea: localStorage,
        }),
      )
    })

    await waitFor(() =>
      expect(screen.getByRole('status', { name: 'End user' })).toHaveTextContent('end-user-b'),
    )
    expect(freshClient.getQueryData(accountASiteOptions.queryKey)).toBeUndefined()
    expect(freshClient.getQueryData(webAppInfoQueryOptions().queryKey)?.end_user_id).toBe(
      'end-user-b',
    )
    expect(freshClient.getQueryData(systemFeaturesOptions.queryKey)).toEqual(systemFeatures)
    expect(fetch).toHaveBeenCalledTimes(2)
    const readAuthHeader = (callIndex: number) => {
      const [input, options] = fetch.mock.calls[callIndex]!
      return input instanceof Request
        ? input.headers.get('Authorization')
        : new Headers(options?.headers).get('Authorization')
    }
    expect(readAuthHeader(0)).toBe('Bearer A')
    expect(readAuthHeader(1)).toBe('Bearer B')
  })

  it('clears stale session queries and store state when remounting after an unmount and cross-tab account change', async () => {
    const fetch = vi
      .spyOn(globalThis, 'fetch')
      .mockResolvedValueOnce(new Response('Account A'))
      .mockResolvedValueOnce(new Response('Account B'))

    const { unmount } = renderApp()
    await screen.findByText('Account A')
    queryClient.setQueryData(connectionsKey, { connection: 'Account A connection' })
    queryClient.setQueryData(consoleKey, { name: 'Studio account' })
    useWebAppStore.setState({
      appInfo: {
        app_id: 'app-id',
        site: { title: 'Account A App' },
      } as ReturnType<typeof useWebAppStore.getState>['appInfo'],
      appParams: {} as ReturnType<typeof useWebAppStore.getState>['appParams'],
      appMeta: { tool_icons: {} },
    })

    // Unmount detaches the storage listener; another tab updates credentials while away.
    unmount()
    localStorage.setItem(ACCESS_TOKEN_LOCAL_STORAGE_NAME, 'B')

    renderApp()

    expect(screen.getByRole('progressbar')).toBeInTheDocument()
    expect(await screen.findByText('Account B')).toBeInTheDocument()
    expect(queryClient.getQueryData(connectionsKey)).toBeUndefined()
    expect(queryClient.getQueryData(consoleKey)).toEqual({ name: 'Studio account' })
    expect(useWebAppStore.getState().appInfo).toBeNull()
    expect(useWebAppStore.getState().appParams).toBeNull()
    expect(useWebAppStore.getState().appMeta).toBeNull()
    expect(fetch).toHaveBeenLastCalledWith(
      '/auth-session-profile',
      expect.objectContaining({ headers: { Authorization: 'Bearer B' } }),
    )
  })
})
