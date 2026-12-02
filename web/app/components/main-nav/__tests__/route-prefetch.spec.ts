import { QueryClient } from '@tanstack/react-query'
import {
  appsListInfiniteOptions,
  appsStarredQueryOptions,
  buildAppListQueryInput,
} from '@/app/components/apps/queries'
import {
  datasetListInfiniteOptions,
  knowledgeSpacesListInfiniteOptions,
} from '@/app/components/datasets/list/queries'
import { publishedAppsInfiniteOptions } from '@/app/components/explore/published-apps/queries'
import { difyRosterInfiniteOptions } from '@/features/agent-v2/roster/queries'
import {
  homeExploreAppsQueryOptions,
  homeExploreBannersQueryOptions,
  homeRecentAppsQueryOptions,
} from '@/features/home/queries'
import { skillsListInfiniteOptions } from '@/features/skills/list/queries'
import { systemFeaturesQueryOptions } from '@/features/system-features/client'
import { consoleQuery } from '@/service/console'
import { prefetchStaticRouteQueries, shouldPrefetchFullStaticRoute } from '../route-prefetch'

const createQueryClient = () =>
  new QueryClient({
    defaultOptions: {
      queries: { retry: false, staleTime: Infinity },
    },
  })

describe('shouldPrefetchFullStaticRoute', () => {
  it.each([
    '/apps',
    '/apps?category=workflow',
    '/datasets',
    '/agents',
    '/skills',
    '/published-apps',
    '/snippets',
    '/marketplace',
    '/contacts',
  ])('enables full route prefetch for sync-shell static route %s', (href) => {
    expect(shouldPrefetchFullStaticRoute(href)).toBe(true)
  })

  it.each([
    '/',
    '/integrations/provider',
    '/app/app-1/overview',
    'https://example.com/apps',
    '//example.com/apps',
  ])('skips full route prefetch for %s', (href) => {
    expect(shouldPrefetchFullStaticRoute(href)).toBe(false)
  })
})

describe('prefetchStaticRouteQueries', () => {
  it('prefetches studio apps and starred apps with parsed remembered query params', () => {
    const queryClient = createQueryClient()
    const infiniteSpy = vi.spyOn(queryClient, 'infiniteQuery').mockResolvedValue({
      pages: [],
      pageParams: [],
    })
    const querySpy = vi.spyOn(queryClient, 'query').mockResolvedValue({ data: [] })

    prefetchStaticRouteQueries(queryClient, '/apps?category=workflow&tagIDs=t1;t2', {
      currentPathname: '/datasets',
      locale: 'en-US',
    })

    const expectedInput = buildAppListQueryInput({
      category: 'workflow',
      creatorIDs: [],
      keywords: '',
      sort_by: 'last_modified',
      tagIDs: ['t1', 't2'],
    })

    expect(infiniteSpy).toHaveBeenCalledWith(
      expect.objectContaining({
        queryKey: appsListInfiniteOptions(expectedInput).queryKey,
      }),
    )
    expect(querySpy).toHaveBeenCalledWith(
      expect.objectContaining({
        queryKey: appsStarredQueryOptions(expectedInput).queryKey,
      }),
    )
  })

  it('prefetches home queries including banners only when system features enable them', () => {
    const queryClient = createQueryClient()
    const querySpy = vi.spyOn(queryClient, 'query').mockResolvedValue({})

    prefetchStaticRouteQueries(queryClient, '/', {
      currentPathname: '/apps',
      locale: 'zh-Hans',
    })

    expect(querySpy).toHaveBeenCalledTimes(2)
    expect(querySpy).toHaveBeenCalledWith(
      expect.objectContaining({
        queryKey: homeExploreAppsQueryOptions('zh-Hans').queryKey,
      }),
    )
    expect(querySpy).toHaveBeenCalledWith(
      expect.objectContaining({
        queryKey: homeRecentAppsQueryOptions().queryKey,
      }),
    )

    querySpy.mockClear()
    queryClient.setQueryData(systemFeaturesQueryOptions().queryKey, {
      enable_explore_banner: true,
    } as never)

    prefetchStaticRouteQueries(queryClient, '/', {
      currentPathname: '/apps',
      locale: 'zh-Hans',
    })

    expect(querySpy).toHaveBeenCalledTimes(3)
    expect(querySpy).toHaveBeenCalledWith(
      expect.objectContaining({
        queryKey: homeExploreBannersQueryOptions('zh-Hans').queryKey,
      }),
    )
  })

  it('prefetches classic datasets by default and agent knowledge spaces when enabled', () => {
    const queryClient = createQueryClient()
    const infiniteSpy = vi.spyOn(queryClient, 'infiniteQuery').mockResolvedValue({
      pages: [],
      pageParams: [],
    })

    prefetchStaticRouteQueries(queryClient, '/datasets?view=agent&creator_ids=u1', {
      currentPathname: '/apps',
      locale: 'en-US',
    })
    expect(infiniteSpy).toHaveBeenCalledWith(
      expect.objectContaining({
        queryKey: datasetListInfiniteOptions({
          creatorIds: ['u1'],
          includeAll: false,
          keyword: '',
          tagIds: [],
        }).queryKey,
      }),
    )

    infiniteSpy.mockClear()
    queryClient.setQueryData(consoleQuery.features.get.queryOptions().queryKey, {
      enable_knowledge_fs: true,
    } as never)

    prefetchStaticRouteQueries(queryClient, '/datasets?view=agent&creator_ids=u1', {
      currentPathname: '/apps',
      locale: 'en-US',
    })
    expect(infiniteSpy).toHaveBeenCalledWith(
      expect.objectContaining({
        queryKey: knowledgeSpacesListInfiniteOptions({
          creatorIds: ['u1'],
          query: '',
          tagIds: [],
        }).queryKey,
      }),
    )
  })

  it('prefetches agents, skills, and published apps queries', () => {
    const queryClient = createQueryClient()
    const infiniteSpy = vi.spyOn(queryClient, 'infiniteQuery').mockResolvedValue({
      pages: [],
      pageParams: [],
    })

    prefetchStaticRouteQueries(queryClient, '/agents', {
      currentPathname: '/',
      locale: 'en-US',
    })
    expect(infiniteSpy).toHaveBeenCalledWith(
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

    infiniteSpy.mockClear()
    prefetchStaticRouteQueries(queryClient, '/skills', {
      currentPathname: '/',
      locale: 'en-US',
    })
    expect(infiniteSpy).toHaveBeenCalledWith(
      expect.objectContaining({
        queryKey: skillsListInfiniteOptions({ keyword: '', selectedTags: [] }).queryKey,
      }),
    )

    infiniteSpy.mockClear()
    prefetchStaticRouteQueries(queryClient, '/published-apps', {
      currentPathname: '/',
      locale: 'en-US',
    })
    expect(infiniteSpy).toHaveBeenCalledWith(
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
    const infiniteSpy = vi.spyOn(queryClient, 'infiniteQuery')
    const querySpy = vi.spyOn(queryClient, 'query')

    prefetchStaticRouteQueries(queryClient, '/apps', {
      currentPathname: '/apps',
      locale: 'en-US',
    })
    prefetchStaticRouteQueries(queryClient, '/my-apps', {
      currentPathname: '/connections',
      locale: 'en-US',
    })
    prefetchStaticRouteQueries(queryClient, 'https://example.com/apps', {
      currentPathname: '/',
      locale: 'en-US',
    })

    expect(infiniteSpy).not.toHaveBeenCalled()
    expect(querySpy).not.toHaveBeenCalled()
  })
})
