import type { LoaderFunctionArgs, ShouldRevalidateFunctionArgs } from 'react-router'
import { createMemoryRouter, matchRoutes } from 'react-router'
import { getStudioRouteQueries } from '@/app/components/apps/queries'
import { learnDifyQueryOptions } from '@/app/components/explore/learn-dify/queries'
import { userProfileQueryOptions } from '@/features/account-profile/client'
import { getRosterRouteQueries } from '@/features/agent-v2/roster/queries'
import {
  homeExploreAppsQueryOptions,
  homeExploreBannersQueryOptions,
  homeRecentAppsQueryOptions,
} from '@/features/home/queries'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { getRootI18n } from '@/i18n/instance'
import { consoleQuery } from '@/service/console'
import { prefetchQuery } from '@/service/prefetch-query'
import { seedAccountProfileQuery } from '@/test/console/account-profile'
import { createSystemFeaturesFixture } from '@/test/console/system-features'
import { getQueryClient } from '../get-query-client'
import { appRoutes } from '../router'
import {
  accountLoader,
  consoleLoader,
  namespacesLoader,
  pageDataLoader,
  systemFeaturesLoader,
} from '../startup-data'

vi.mock('@/features/agent-v2/feature-flag', () => ({ isAgentV2Enabled: () => true }))

const runLoader = async (
  { loader }: Pick<typeof accountLoader, 'loader'>,
  path = '/apps',
  params: LoaderFunctionArgs['params'] = {},
) => {
  if (typeof loader !== 'function') throw new TypeError('Expected a loader function')
  const args = { request: new Request(`http://localhost${path}`), params }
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
    fetchMock.mockReset()
    vi.stubGlobal('fetch', fetchMock)
    seedAccountProfileQuery(getQueryClient(), { current_workspace_member_status: 'active' })
  })

  afterEach(() => {
    // Loaders stop waiting before a failed request stops retrying. Cancel it while `fetch` is mocked.
    getQueryClient().clear()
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
    getQueryClient().removeQueries({ queryKey: userProfileQueryOptions().queryKey })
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

  it.each(['disabled', null] as const)(
    'loads only the account before workspace recovery when the current seat is %s',
    async (current_workspace_member_status) => {
      getQueryClient().removeQueries({ queryKey: userProfileQueryOptions().queryKey })
      fetchMock.mockImplementation(async () => json({ current_workspace_member_status }))

      await Promise.all([
        runLoader(consoleLoader),
        runLoader(pageDataLoader('/apps', { waitAtStartup: true })),
      ])

      expect(fetchMock).toHaveBeenCalledOnce()
      const [profileRequest] = fetchMock.mock.calls[0]!
      expect(new URL((profileRequest as Request).url).pathname).toMatch(/\/account\/profile$/)
      expect(matchRoutes(appRoutes, '/workspace-unavailable')?.at(-1)?.route.path).toBe(
        'workspace-unavailable',
      )
    },
  )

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

  it.each([
    ['/agents', '/agents?keyword=sales', {}, ['/agent?name=sales']],
    ['/agents', '/agents?agent_type=external', {}, []],
    ['/agents/:agentId', '/agents/a1/logs', { agentId: 'a1' }, ['/agent/a1']],
    ['/skills', '/skills?keyword=sales', {}, ['/workspaces/current/skills?keyword=sales']],
    ['/published-apps', '/published-apps?category=workflow', {}, ['/installed-apps?mode=workflow']],
    // The draft is missing on purpose: the previous page may still be saving it.
    ['/app/:appId', '/app/a1/workflow', { appId: 'a1' }, ['/apps/a1']],
    ['/app/:appId/configuration', '/app/a1/configuration', { appId: 'a1' }, ['/files/upload']],
    ['/datasets/:datasetId', '/datasets/d1/documents', { datasetId: 'd1' }, ['/datasets/d1']],
    [
      '/datasets/:datasetId/documents',
      '/datasets/d1/documents?page=3&status=enabled&sort=hit_count',
      { datasetId: 'd1' },
      ['/datasets/d1/documents?page=3&status=available&sort=hit_count'],
    ],
    [
      '/integrations/*',
      '/integrations/model-provider',
      { '*': 'model-provider' },
      [
        '/workspaces/current/model-providers/summary',
        '/trial-models',
        '/workspaces/current/model-providers/credits',
      ],
    ],
    [
      '/integrations/*',
      '/integrations/data-source',
      { '*': 'data-source' },
      ['/auth/plugin/datasource/list'],
    ],
    ['/integrations/*', '/integrations/tools/mcp', { '*': 'tools/mcp' }, []],
  ] as const)('starts only the requests of %s for %s', async (route, path, params, expected) => {
    getQueryClient().setQueryData(
      systemFeaturesQueryOptions().queryKey,
      createSystemFeaturesFixture({ deployment_edition: 'CLOUD' }),
    )
    fetchMock.mockImplementation(async () => json({}))

    await runLoader(pageDataLoader(route), path, params)
    await vi.dynamicImportSettled()
    await vi.waitFor(() => expect(getQueryClient().isFetching()).toBe(0))

    const paths = fetchMock.mock.calls.map(([input]) => {
      const { pathname, searchParams } = new URL((input as Request).url)
      return {
        path: pathname.replace(/^.*\/console\/api/, ''),
        ...Object.fromEntries(searchParams),
      }
    })
    expect(paths).toHaveLength(expected.length)
    for (const url of expected) {
      const [path, search] = url.split('?')
      const filters = Object.fromEntries(new URLSearchParams(search))
      expect(paths).toContainEqual(expect.objectContaining({ path, ...filters }))
    }
  })

  it.each([
    ['/datasets/:datasetId', { datasetId: 'dataset-1' }, '/datasets/dataset-1'],
    ['/agents/:agentId', { agentId: 'agent-1' }, '/agents/agent-1'],
  ] as const)('gives up at once on a missing page of %s', async (route, params, path) => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    fetchMock.mockImplementation(async () => json({ code: 'not_found', status: 404 }, 404))

    await runLoader(pageDataLoader(route), path, params)
    await vi.waitFor(() => expect(fetchMock).toHaveBeenCalled())
    await vi.advanceTimersByTimeAsync(10_000)

    expect(fetchMock).toHaveBeenCalledOnce()
  })

  it('starts the requests again for another app, but not for new filters', () => {
    const { shouldRevalidate } = pageDataLoader('/app/:appId')
    const revalidate = (currentParams: object, nextParams: object) =>
      shouldRevalidate?.({ currentParams, nextParams } as ShouldRevalidateFunctionArgs)

    expect(revalidate({ appId: 'a1' }, { appId: 'a2' })).toBe(true)
    expect(revalidate({ appId: 'a1' }, { appId: 'a1' })).toBe(false)
  })

  describe('pages that keep the startup screen for their main content', () => {
    const loader = pageDataLoader('/apps', { waitAtStartup: true })
    const [list, starred] = getStudioRouteQueries(new URLSearchParams())
    const listPage = { data: [], page: 1, limit: 30, total: 0, has_more: false }
    const isStarred = (input: Parameters<typeof fetch>[0]) =>
      (input as Request).url.includes('/starred')
    const startUp = () => {
      document.body.innerHTML = '<div id="root"></div>'
      onTestFinished(() => document.body.replaceChildren())
    }
    const getStatus = (query = list) => getQueryClient().getQueryState(query!.queryKey)?.status

    it.each([
      { path: '/apps', getQueries: getStudioRouteQueries },
      { path: '/agents', getQueries: getRosterRouteQueries },
      {
        path: '/integrations/model-provider',
        params: { '*': 'model-provider' },
        getQueries: () => [
          consoleQuery.workspaces.current.modelProviders.summary.get.queryOptions(),
        ],
      },
    ])(
      'has the content of $path ready before the app renders',
      async ({ path, params, getQueries }) => {
        startUp()
        fetchMock.mockImplementation(async () => json(listPage))
        const route = matchRoutes(appRoutes, path)!.at(-1)!.route

        await runLoader(route as typeof accountLoader, path, params)

        const queries = getQueries(new URLSearchParams())
        expect(queries).not.toHaveLength(0)
        for (const query of queries) expect(getStatus(query)).toBe('success')
      },
    )

    it('has the content of Home ready before the app renders, without waiting for the lessons', async () => {
      startUp()
      fetchMock.mockImplementation(async (input) => {
        const { pathname } = new URL((input as Request).url)
        if (pathname.endsWith('/learn-dify')) return new Promise<Response>(() => {})
        return json(
          pathname.endsWith('/system-features')
            ? createSystemFeaturesFixture({ enable_explore_banner: true, enable_learn_app: true })
            : {},
        )
      })
      const route = matchRoutes(appRoutes, '/')!.at(-1)!.route

      await runLoader(route as typeof accountLoader, '/')

      const status = (queryKey: readonly unknown[]) =>
        getQueryClient().getQueryState(queryKey)?.status
      expect(status(homeExploreAppsQueryOptions('en-US').queryKey)).toBe('success')
      expect(status(homeRecentAppsQueryOptions().queryKey)).toBe('success')
      expect(status(homeExploreBannersQueryOptions('en-US').queryKey)).toBe('success')
      expect(status(learnDifyQueryOptions('en-US').queryKey)).toBe('pending')
    })

    it.each([
      { name: 'before the app renders', markup: '<div id="root"></div>' },
      {
        name: 'while the app starts',
        markup: '<div id="root"><div data-app-loading></div></div>',
      },
    ])('waits at most three seconds $name', async ({ markup }) => {
      await import('@/app/components/main-nav/route-prefetch')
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
      expect(getStatus()).toBe('pending')
    })

    it('opens the page inside the app once the requests have started, without their data', async () => {
      await import('@/app/components/main-nav/route-prefetch')
      vi.useFakeTimers()
      document.body.innerHTML = '<div id="root"><main></main></div>'
      onTestFinished(() => document.body.replaceChildren())
      fetchMock.mockImplementation(() => new Promise(() => {}))
      const statusesOnOpen: unknown[] = []
      void runLoader(loader).then(() => statusesOnOpen.push(getStatus(), getStatus(starred)))

      await vi.advanceTimersByTimeAsync(10)

      // A page that renders before the request starts throws an old error from the cache.
      expect(statusesOnOpen).toEqual(['pending', 'pending'])
    })

    it('keeps waiting for the other content when one request fails', async () => {
      startUp()
      fetchMock.mockImplementation(async (input) => {
        if (isStarred(input)) return json({ message: 'Forbidden' }, 403)
        await new Promise((resolve) => setTimeout(resolve, 100))
        return json(listPage)
      })

      await expect(runLoader(loader)).resolves.toBeNull()

      expect(getStatus(starred)).toBe('error')
      expect(getStatus()).toBe('success')
    })

    it('requests failed content again when a link leads to the open page', async () => {
      fetchMock.mockImplementation(async () => json({ message: 'Forbidden' }, 403))
      const router = createMemoryRouter([{ path: '/apps', ...loader }], {
        initialEntries: ['/apps'],
      })
      onTestFinished(() => router.dispose())
      await vi.waitFor(() => expect(router.state.initialized).toBe(true))
      await vi.waitFor(() => expect(getStatus()).toBe('error'))
      fetchMock.mockImplementation(async () => json(listPage))

      await router.navigate('/apps')
      await vi.waitFor(() => expect(getStatus()).toBe('success'))

      // Filters change the address without the router, so the link's address can differ from its own.
      const [filtered] = getStudioRouteQueries(new URLSearchParams('category=chat'))
      await router.navigate('/apps?category=chat')
      await vi.waitFor(() => expect(getStatus(filtered)).toBe('success'))
    })

    it('retries content that a link already started to request', async () => {
      await import('@/app/components/main-nav/route-prefetch')
      startUp()
      vi.useFakeTimers()
      fetchMock.mockImplementation(async () => json(listPage))
      fetchMock.mockImplementationOnce(async () => json({ message: 'Unavailable' }, 503))

      void prefetchQuery(getQueryClient(), list!)
      const loading = runLoader(loader)
      await vi.advanceTimersByTimeAsync(1100)
      await loading

      expect(getStatus()).toBe('success')
    })
  })

  it('loads the namespaces a route asks for', async () => {
    await runLoader(namespacesLoader('login'))

    expect(getRootI18n().hasLoadedNamespace('login')).toBe(true)
  })
})
