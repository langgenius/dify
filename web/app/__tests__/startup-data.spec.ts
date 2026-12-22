import type { LoaderFunctionArgs } from 'react-router'
import { ORPCError } from '@orpc/client'
import { queryOptions } from '@tanstack/react-query'
import { delay } from 'es-toolkit/promise'
import { createMemoryRouter } from 'react-router'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { getRootI18n } from '@/i18n/instance'
import { consoleQuery } from '@/service/console'
import { createSystemFeaturesFixture } from '@/test/console/system-features'
import { getQueryClient } from '../get-query-client'
import {
  accountLoader,
  consoleLoader,
  namespacesLoader,
  pageQueriesLoader,
  systemFeaturesLoader,
} from '../startup-data'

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

    it('requests the content again when the open page is visited again, not when its filters change', async () => {
      const getQueries = vi.fn<(searchParams: URLSearchParams) => []>(() => [])
      const router = createMemoryRouter(
        [{ path: '/apps', ...pageQueriesLoader(async () => getQueries) }],
        { initialEntries: ['/apps'] },
      )
      await vi.waitFor(() => expect(router.state.initialized).toBe(true))
      expect(getQueries).toHaveBeenCalledTimes(1)

      await router.navigate('/apps?category=chat')
      expect(getQueries).toHaveBeenCalledTimes(1)
      await router.navigate('/apps?category=chat')
      expect(getQueries).toHaveBeenCalledTimes(2)
      router.dispose()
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

    it('leaves a failed request to the page instead of failing the route', async () => {
      vi.useFakeTimers()
      fetchMock.mockImplementation(async () => json({ message: 'Unavailable' }, 503))

      const loading = runLoader(loader)
      await vi.advanceTimersByTimeAsync(1000)

      await expect(loading).resolves.toBeNull()
    })
  })

  it('loads the namespaces a route asks for', async () => {
    await runLoader(namespacesLoader('login'))

    expect(getRootI18n().hasLoadedNamespace('login')).toBe(true)
  })
})
