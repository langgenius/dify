import { QueryClient } from '@tanstack/react-query'
import {
  appsListInfiniteOptions,
  appsStarredQueryOptions,
  buildAppListQueryInput,
} from '@/app/components/apps/queries'
import { datasetListInfiniteOptions } from '@/app/components/datasets/list/queries'
import { publishedAppsInfiniteOptions } from '@/app/components/explore/published-apps/queries'
import { difyRosterInfiniteOptions } from '@/features/agent-v2/roster/queries'
import {
  homeExploreAppsQueryOptions,
  homeExploreBannersQueryOptions,
  homeRecentAppsQueryOptions,
} from '@/features/home/queries'
import { skillsListInfiniteOptions } from '@/features/skills/list/queries'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { canPrefetchStaticRoute, prefetchStaticRouteQueries } from '../route-prefetch'

vi.mock('@/features/agent-v2/feature-flag', () => ({ isAgentV2Enabled: () => true }))

const createQueryClient = () =>
  new QueryClient({
    defaultOptions: {
      queries: { retry: false, staleTime: Infinity },
    },
  })

describe('canPrefetchStaticRoute', () => {
  it('returns true only for other prefetchable console static routes', () => {
    expect(canPrefetchStaticRoute('/apps?category=workflow', '/datasets')).toBe(true)
    expect(canPrefetchStaticRoute('/', '/apps')).toBe(true)
    expect(canPrefetchStaticRoute('/datasets', '/apps')).toBe(true)
    expect(canPrefetchStaticRoute('/agents', '/apps')).toBe(true)
    expect(canPrefetchStaticRoute('/skills', '/apps')).toBe(true)
    expect(canPrefetchStaticRoute('/published-apps', '/apps')).toBe(true)

    expect(canPrefetchStaticRoute('/apps', '/apps')).toBe(false)
    expect(canPrefetchStaticRoute('/apps?category=workflow', '/apps')).toBe(false)
    expect(canPrefetchStaticRoute('/my-apps', '/connections')).toBe(false)
    expect(canPrefetchStaticRoute('https://example.com/apps', '/')).toBe(false)
    expect(canPrefetchStaticRoute('//example.com/apps', '/')).toBe(false)
  })
})

describe('prefetchStaticRouteQueries', () => {
  it('prefetches studio apps and starred apps with parsed remembered query params', () => {
    const queryClient = createQueryClient()
    const prefetch = vi.fn()
    const prefetchInfinite = vi.fn()

    prefetchStaticRouteQueries({
      queryClient,
      href: '/apps?category=workflow&tagIDs=t1;t2',
      currentPathname: '/datasets',
      locale: 'en-US',
      prefetch,
      prefetchInfinite,
    })

    const expectedInput = buildAppListQueryInput({
      category: 'workflow',
      creatorIDs: [],
      keywords: '',
      sort_by: 'last_modified',
      tagIDs: ['t1', 't2'],
    })

    expect(prefetchInfinite).toHaveBeenCalledWith(
      expect.objectContaining({
        queryKey: appsListInfiniteOptions(expectedInput).queryKey,
      }),
    )
    expect(prefetch).toHaveBeenCalledWith(
      expect.objectContaining({
        queryKey: appsStarredQueryOptions(expectedInput).queryKey,
      }),
    )
  })

  it('prefetches home queries including banners only when system features enable them', () => {
    const queryClient = createQueryClient()
    const prefetch = vi.fn()
    const prefetchInfinite = vi.fn()

    prefetchStaticRouteQueries({
      queryClient,
      href: '/',
      currentPathname: '/apps',
      locale: 'zh-Hans',
      prefetch,
      prefetchInfinite,
    })

    expect(prefetch).toHaveBeenCalledTimes(2)
    expect(prefetch).toHaveBeenCalledWith(
      expect.objectContaining({
        queryKey: homeExploreAppsQueryOptions('zh-Hans').queryKey,
      }),
    )
    expect(prefetch).toHaveBeenCalledWith(
      expect.objectContaining({
        queryKey: homeRecentAppsQueryOptions().queryKey,
      }),
    )

    prefetch.mockClear()
    queryClient.setQueryData(systemFeaturesQueryOptions().queryKey, {
      enable_explore_banner: true,
    } as never)

    prefetchStaticRouteQueries({
      queryClient,
      href: '/',
      currentPathname: '/apps',
      locale: 'zh-Hans',
      prefetch,
      prefetchInfinite,
    })

    expect(prefetch).toHaveBeenCalledTimes(3)
    expect(prefetch).toHaveBeenCalledWith(
      expect.objectContaining({
        queryKey: homeExploreBannersQueryOptions('zh-Hans').queryKey,
      }),
    )
  })

  it('prefetches datasets, agents, skills, and published apps queries', () => {
    const queryClient = createQueryClient()
    const prefetch = vi.fn()
    const prefetchInfinite = vi.fn()

    prefetchStaticRouteQueries({
      queryClient,
      href: '/datasets?creator_ids=u1',
      currentPathname: '/apps',
      locale: 'en-US',
      prefetch,
      prefetchInfinite,
    })
    expect(prefetchInfinite).toHaveBeenCalledWith(
      expect.objectContaining({
        queryKey: datasetListInfiniteOptions({
          creatorIds: ['u1'],
          includeAll: false,
          keyword: '',
          tagIds: [],
        }).queryKey,
      }),
    )

    prefetchInfinite.mockClear()
    prefetchStaticRouteQueries({
      queryClient,
      href: '/agents',
      currentPathname: '/',
      locale: 'en-US',
      prefetch,
      prefetchInfinite,
    })
    expect(prefetchInfinite).toHaveBeenCalledWith(
      expect.objectContaining({
        queryKey: difyRosterInfiniteOptions({
          keyword: '',
          tagIds: [],
          createdByMe: false,
          filter: 'all',
          sortBy: 'last_modified',
        }).queryKey,
      }),
    )

    prefetchInfinite.mockClear()
    prefetchStaticRouteQueries({
      queryClient,
      href: '/skills',
      currentPathname: '/',
      locale: 'en-US',
      prefetch,
      prefetchInfinite,
    })
    expect(prefetchInfinite).toHaveBeenCalledWith(
      expect.objectContaining({
        queryKey: skillsListInfiniteOptions({ keyword: '', selectedTags: [] }).queryKey,
      }),
    )

    prefetchInfinite.mockClear()
    prefetchStaticRouteQueries({
      queryClient,
      href: '/published-apps',
      currentPathname: '/',
      locale: 'en-US',
      prefetch,
      prefetchInfinite,
    })
    expect(prefetchInfinite).toHaveBeenCalledWith(
      expect.objectContaining({
        queryKey: publishedAppsInfiniteOptions({
          category: 'all',
          sortBy: 'recently_created',
        }).queryKey,
      }),
    )
  })

  it('skips prefetching for the current pathname, unknown routes, and external URLs', () => {
    const queryClient = createQueryClient()
    const prefetch = vi.fn()
    const prefetchInfinite = vi.fn()

    prefetchStaticRouteQueries({
      queryClient,
      href: '/apps',
      currentPathname: '/apps',
      locale: 'en-US',
      prefetch,
      prefetchInfinite,
    })
    prefetchStaticRouteQueries({
      queryClient,
      href: '/my-apps',
      currentPathname: '/connections',
      locale: 'en-US',
      prefetch,
      prefetchInfinite,
    })
    prefetchStaticRouteQueries({
      queryClient,
      href: 'https://example.com/apps',
      currentPathname: '/',
      locale: 'en-US',
      prefetch,
      prefetchInfinite,
    })

    expect(prefetchInfinite).not.toHaveBeenCalled()
    expect(prefetch).not.toHaveBeenCalled()
  })
})

it('does not request the Dify roster for a link to the external agents', () => {
  const prefetchInfinite = vi.fn()

  prefetchStaticRouteQueries({
    queryClient: createQueryClient(),
    href: '/agents?agent_type=external',
    locale: 'en-US',
    prefetch: vi.fn(),
    prefetchInfinite,
  })

  expect(prefetchInfinite).not.toHaveBeenCalled()
})
