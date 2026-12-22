import type { LoaderFunctionArgs } from 'react-router'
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
  pageDataLoader,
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

  it('starts the page requests with the filters of the URL and does not wait for them', async () => {
    fetchMock.mockImplementation(() => new Promise(() => {}))

    await expect(
      runLoader(pageDataLoader('/apps'), '/apps?category=workflow&keywords=sales'),
    ).resolves.toBeNull()

    await vi.waitFor(() => {
      const urls = fetchMock.mock.calls.map(([input]) => new URL((input as Request).url))
      const list = urls.find(({ pathname }) => pathname.endsWith('/apps'))
      expect(list?.searchParams.get('mode')).toBe('workflow')
      expect(list?.searchParams.get('name')).toBe('sales')
      expect(urls.some(({ pathname }) => pathname.endsWith('/apps/starred'))).toBe(true)
    })
  })

  it.each([true, false])(
    'requests the home banners only when they are on: %s',
    async (enable_explore_banner) => {
      const requested: string[] = []
      fetchMock.mockImplementation(async (input) => {
        const { pathname } = new URL((input as Request).url)
        requested.push(pathname.replace(/^.*\/console\/api/, ''))
        return json(
          pathname.endsWith('/system-features')
            ? createSystemFeaturesFixture({ enable_explore_banner })
            : {},
        )
      })

      await runLoader(pageDataLoader('/'), '/')
      await vi.waitFor(() => expect(requested).toContain('/apps/recent'))
      await vi.waitFor(() =>
        expect(getQueryClient().getQueryData(systemFeaturesQueryOptions().queryKey)).toBeDefined(),
      )
      await vi.waitFor(() => expect(getQueryClient().isFetching()).toBe(0))

      expect(requested.includes('/explore/banners')).toBe(enable_explore_banner)
    },
  )

  it('loads the namespaces a route asks for', async () => {
    await runLoader(namespacesLoader('login'))

    expect(getRootI18n().hasLoadedNamespace('login')).toBe(true)
  })
})
