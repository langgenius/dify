import type { LoaderFunctionArgs } from 'react-router'
import { ORPCError } from '@orpc/client'
import { queryOptions } from '@tanstack/react-query'
import { delay } from 'es-toolkit/promise'
import { createMemoryRouter, matchRoutes } from 'react-router'
import { getStudioRouteQueries } from '@/app/components/apps/queries'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import { getRosterRouteQueries } from '@/features/agent-v2/roster/queries'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { getRootI18n } from '@/i18n/instance'
import { consoleQuery } from '@/service/console'
import { prefetchQuery } from '@/service/prefetch-query'
import { createSystemFeaturesFixture } from '@/test/console/system-features'
import { getQueryClient } from '../get-query-client'
import { appRoutes } from '../router'
import {
  accountLoader,
  consoleLoader,
  namespacesLoader,
  pageQueriesLoader,
  systemFeaturesLoader,
} from '../startup-data'

vi.mock('@/features/agent-v2/feature-flag', () => ({ isAgentV2Enabled: () => true }))

const runLoader = async ({ loader }: typeof accountLoader, path = '/apps') => {
  if (typeof loader !== 'function') throw new TypeError('Expected a loader function')
  const args = { request: new Request(`http://localhost${path}`), params: {} }
  return loader(args as LoaderFunctionArgs)
}

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/json' },
  })

describe('startup data loaders', () => {
  const fetchMock = vi.fn<typeof fetch>()

  beforeEach(() => {
    getQueryClient().clear()
    fetchMock.mockReset()
    vi.stubGlobal('fetch', fetchMock)
  })

  afterEach(() => {
    vi.useRealTimers()
    vi.unstubAllGlobals()
    delete document.documentElement.dataset.appUnavailable
  })

  it('has the system features ready before the first render', async () => {
    fetchMock.mockImplementation(async () => json(createSystemFeaturesFixture()))

    await runLoader(systemFeaturesLoader)

    expect(getQueryClient().getQueryData(systemFeaturesQueryOptions().queryKey)).toBeDefined()
  })

  it('does not request system features for the error document', async () => {
    await runLoader(systemFeaturesLoader, '/webapp-unavailable')
    document.documentElement.dataset.appUnavailable = '1'
    await runLoader(systemFeaturesLoader, '/chat/token')

    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('stops waiting for a request that hangs', async () => {
    vi.useFakeTimers()
    fetchMock.mockImplementation(() => new Promise(() => {}))
    let finished = false
    const loading = runLoader(systemFeaturesLoader).then(() => {
      finished = true
    })

    await vi.advanceTimersByTimeAsync(900)
    expect(finished).toBe(false)
    await vi.advanceTimersByTimeAsync(100)
    await loading
    expect(finished).toBe(true)
  })

  it('retries a brief outage before treating it as an error', async () => {
    vi.useFakeTimers()
    fetchMock.mockImplementationOnce(async () => json({ message: 'Unavailable' }, 503))
    fetchMock.mockImplementation(async () => json(createSystemFeaturesFixture()))
    const { queryKey } = systemFeaturesQueryOptions()

    const loading = runLoader(systemFeaturesLoader)
    await vi.advanceTimersByTimeAsync(500)
    expect(getQueryClient().getQueryState(queryKey)?.status).toBe('pending')
    await vi.advanceTimersByTimeAsync(3000)
    await loading

    expect(getQueryClient().getQueryData(queryKey)).toBeDefined()
  })

  it('leaves a failed account request to the page instead of failing the route', async () => {
    fetchMock.mockImplementation(async () => json({ message: 'Forbidden' }, 403))

    await expect(runLoader(accountLoader)).resolves.toBeNull()
  })

  it('reuses the account that is already loaded', async () => {
    getQueryClient().setQueryData(userProfileQueryOptions().queryKey, {} as never, { updatedAt: 1 })

    await runLoader(accountLoader)

    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('has everything the navigation depends on ready before the console lays out', async () => {
    fetchMock.mockImplementation(async () => json({}))

    await runLoader(consoleLoader)

    const { current } = consoleQuery.workspaces
    for (const { queryKey } of [
      current.rbac.myPermissions.get.queryOptions(),
      current.summary.get.queryOptions(),
      consoleQuery.features.get.queryOptions(),
    ])
      expect(getQueryClient().getQueryState(queryKey)?.status).toBe('success')
  })

  describe('page queries', () => {
    const tags = consoleQuery.tags.get.queryOptions({ input: { query: { type: 'app' } } })
    const loader = pageQueriesLoader(async () => () => [tags])

    it.each([
      { path: '/apps', getQueries: getStudioRouteQueries },
      { path: '/agents', getQueries: getRosterRouteQueries },
    ])(
      'requests what $path shows first when the route is entered',
      async ({ path, getQueries }) => {
        fetchMock.mockImplementation(async () => json({ data: [], has_more: false, page: 1 }))
        const route = matchRoutes(appRoutes, path)!.at(-1)!.route

        await runLoader(route as typeof accountLoader, path)

        const queries = getQueries(new URLSearchParams())
        expect(queries).not.toHaveLength(0)
        for (const { queryKey } of queries)
          expect(getQueryClient().getQueryState(queryKey)?.status).toBe('success')
      },
    )

    it('has the main content ready before the page renders', async () => {
      fetchMock.mockImplementation(async () => json([]))

      await runLoader(loader)

      expect(getQueryClient().getQueryData(tags.queryKey)).toEqual([])
    })

    it('passes the address filters to the page queries', async () => {
      const getQueries = vi.fn<(searchParams: URLSearchParams) => []>(() => [])

      await runLoader(
        pageQueriesLoader(async () => getQueries),
        '/apps?category=chat',
      )

      expect(getQueries.mock.calls[0]![0].get('category')).toBe('chat')
    })

    it('opens the page when its content takes longer than a second', async () => {
      vi.useFakeTimers()
      fetchMock.mockImplementation(() => new Promise(() => {}))
      let finished = false
      const loading = runLoader(loader).then(() => {
        finished = true
      })

      await vi.advanceTimersByTimeAsync(900)
      expect(finished).toBe(false)
      await vi.advanceTimersByTimeAsync(200)
      await loading
      expect(getQueryClient().getQueryState(tags.queryKey)?.status).toBe('pending')
    })

    it.each([
      { name: 'before the app renders', markup: '<div id="root"></div>' },
      { name: 'while the app starts', markup: '<div id="root"><div data-app-loading></div></div>' },
    ])('keeps the startup screen up to three seconds $name', async ({ markup }) => {
      vi.useFakeTimers()
      document.body.innerHTML = markup
      onTestFinished(() => document.body.replaceChildren())
      fetchMock.mockImplementation(() => new Promise(() => {}))
      let finished = false
      const loading = runLoader(loader).then(() => {
        finished = true
      })

      await vi.advanceTimersByTimeAsync(2900)
      expect(finished).toBe(false)
      await vi.advanceTimersByTimeAsync(200)
      await loading
      expect(finished).toBe(true)
    })

    it('opens at once with content that is already loaded, however old', async () => {
      getQueryClient().setQueryData(tags.queryKey, [], { updatedAt: 1 })

      await runLoader(loader)

      expect(fetchMock).not.toHaveBeenCalled()
    })

    it('requests failed content again when a link leads to the open page', async () => {
      const queryFn = vi
        .fn<() => Promise<unknown>>()
        .mockRejectedValueOnce(new ORPCError('UNAUTHORIZED', { status: 401 }))
        .mockResolvedValue([])
      const list = queryOptions({ queryKey: ['list'], queryFn })
      const router = createMemoryRouter(
        [{ path: '/apps', ...pageQueriesLoader(async () => () => [list]) }],
        { initialEntries: ['/apps'] },
      )
      onTestFinished(() => router.dispose())
      await vi.waitFor(() => expect(router.state.initialized).toBe(true))
      expect(getQueryClient().getQueryState(list.queryKey)?.status).toBe('error')

      // Filters change the address without the router, so the link's address can differ from its own.
      await router.navigate('/apps?category=chat')

      expect(getQueryClient().getQueryData(list.queryKey)).toEqual([])
      await router.navigate('/apps?category=chat')
      expect(queryFn).toHaveBeenCalledTimes(2)
    })

    it('retries content that a link already started to request', async () => {
      vi.useFakeTimers()
      const queryFn = vi
        .fn<() => Promise<unknown>>()
        .mockRejectedValueOnce(new ORPCError('SERVICE_UNAVAILABLE', { status: 503 }))
        .mockResolvedValue([])
      const list = queryOptions({ queryKey: ['list'], queryFn })

      void prefetchQuery(getQueryClient(), list)
      const loading = runLoader(pageQueriesLoader(async () => () => [list]))
      await vi.advanceTimersByTimeAsync(1000)
      await loading

      expect(getQueryClient().getQueryData(list.queryKey)).toEqual([])
    })

    it('keeps waiting for the other content when one request fails', async () => {
      const failing = queryOptions({
        queryKey: ['failing'],
        queryFn: async (): Promise<unknown> => {
          throw new ORPCError('UNAUTHORIZED', { status: 401 })
        },
      })
      fetchMock.mockImplementation(async () => {
        await delay(100)
        return json([])
      })

      await runLoader(pageQueriesLoader(async () => () => [failing, tags]))

      expect(getQueryClient().getQueryState(failing.queryKey)?.status).toBe('error')
      expect(getQueryClient().getQueryData(tags.queryKey)).toEqual([])
    })
  })

  it('loads the namespaces a route asks for', async () => {
    await runLoader(namespacesLoader('login'))

    expect(getRootI18n().hasLoadedNamespace('login')).toBe(true)
  })
})
