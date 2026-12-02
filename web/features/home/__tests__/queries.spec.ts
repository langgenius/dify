import { QueryClient } from '@tanstack/react-query'
import { describe, expect, it, vi } from 'vite-plus/test'
import { consoleQuery } from '@/service/console'
import {
  homeExploreAppsQueryOptions,
  homeExploreBannersQueryOptions,
  homeRecentAppsQueryOptions,
  prefetchHomeRouteQueries,
} from '../queries'

describe('home route queries', () => {
  it('matches consoleQuery keys for explore apps, recent apps, and banners', () => {
    expect(homeExploreAppsQueryOptions('en-US').queryKey).toEqual(
      consoleQuery.explore.apps.get.queryKey({ input: { query: { language: 'en-US' } } }),
    )
    expect(homeRecentAppsQueryOptions().queryKey).toEqual(
      consoleQuery.apps.recent.get.queryKey({ input: { query: { limit: 8 } } }),
    )
    expect(homeExploreBannersQueryOptions('ja-JP').queryKey).toEqual(
      consoleQuery.explore.banners.get.queryKey({ input: { query: { language: 'ja-JP' } } }),
    )
  })

  it('prefetches explore apps and recent apps without banners when banner is disabled', () => {
    const queryClient = new QueryClient()
    const querySpy = vi.spyOn(queryClient, 'query').mockResolvedValue(undefined as never)

    prefetchHomeRouteQueries(queryClient, {
      locale: 'en-US',
      enableExploreBanner: false,
    })

    expect(querySpy).toHaveBeenCalledTimes(2)
    expect(querySpy.mock.calls.map(([options]) => options.queryKey)).toEqual([
      homeExploreAppsQueryOptions('en-US').queryKey,
      homeRecentAppsQueryOptions().queryKey,
    ])
  })

  it('prefetches explore banners alongside templates and recent apps when banner is enabled', () => {
    const queryClient = new QueryClient()
    const querySpy = vi.spyOn(queryClient, 'query').mockResolvedValue(undefined as never)

    prefetchHomeRouteQueries(queryClient, {
      locale: 'zh-Hans',
      enableExploreBanner: true,
    })

    expect(querySpy).toHaveBeenCalledTimes(3)
    expect(querySpy.mock.calls.map(([options]) => options.queryKey)).toEqual([
      homeExploreAppsQueryOptions('zh-Hans').queryKey,
      homeRecentAppsQueryOptions().queryKey,
      homeExploreBannersQueryOptions('zh-Hans').queryKey,
    ])
  })

  it('swallows prefetch rejections cleanly', async () => {
    const queryClient = new QueryClient()
    vi.spyOn(queryClient, 'query').mockRejectedValue(new Error('network error'))

    expect(() =>
      prefetchHomeRouteQueries(queryClient, {
        locale: 'en-US',
        enableExploreBanner: true,
      }),
    ).not.toThrow()

    await Promise.resolve()
  })
})
