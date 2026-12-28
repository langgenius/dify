// @vitest-environment node

import { describe, expect, it } from 'vite-plus/test'
import { consoleQuery } from '@/service/console'
import {
  homeExploreAppsQueryOptions,
  homeExploreBannersQueryOptions,
  homeRecentAppsQueryOptions,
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
})
