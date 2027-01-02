// @vitest-environment node

import type { InstalledAppListResponse } from '@dify/contracts/api/console/installed-apps/types.gen'
import { describe, expect, it } from 'vite-plus/test'
import { consoleQuery } from '@/service/console'
import { parsePublishedAppsUrlQuery, publishedAppsInfiniteOptions } from '../queries'

describe('published apps route queries', () => {
  describe('parsePublishedAppsUrlQuery', () => {
    it('returns defaults when search params are omitted or empty', () => {
      const defaults = {
        view: 'all',
        category: 'all',
        sort_by: 'recently_created',
      }

      expect(parsePublishedAppsUrlQuery()).toEqual(defaults)
      expect(parsePublishedAppsUrlQuery('')).toEqual(defaults)
      expect(parsePublishedAppsUrlQuery(new URLSearchParams())).toEqual(defaults)
    })

    it('parses valid view, category, and sort_by values across input formats', () => {
      const expected = {
        view: 'starred',
        category: 'workflow',
        sort_by: 'earliest_created',
      }
      const query = 'view=starred&category=workflow&sort_by=earliest_created'

      expect(parsePublishedAppsUrlQuery(`?${query}`)).toEqual(expected)
      expect(parsePublishedAppsUrlQuery(query)).toEqual(expected)
      expect(parsePublishedAppsUrlQuery(`/published-apps?${query}`)).toEqual(expected)
      expect(parsePublishedAppsUrlQuery(new URLSearchParams(query))).toEqual(expected)
    })

    it('falls back to defaults for unsupported view, category, or sort_by values', () => {
      expect(
        parsePublishedAppsUrlQuery('?view=unknown&category=channel&sort_by=last_modified'),
      ).toEqual({
        view: 'all',
        category: 'all',
        sort_by: 'recently_created',
      })
    })
  })

  describe('publishedAppsInfiniteOptions', () => {
    it('matches consoleQuery.installedApps.get infinite key and stops on repeated cursors', () => {
      const options = publishedAppsInfiniteOptions({
        category: 'workflow',
        sortBy: 'earliest_created',
      })
      const directOptions = consoleQuery.installedApps.get.infiniteOptions({
        input: (cursor: string | undefined) => ({
          query: { limit: 100, cursor, mode: 'workflow', sort_by: 'earliest_created' },
        }),
        initialPageParam: undefined as string | undefined,
        getNextPageParam: () => undefined,
      })

      expect(options.queryKey).toEqual(directOptions.queryKey)
      expect(options.initialPageParam).toBeUndefined()

      const pageWithNext: InstalledAppListResponse = {
        installed_apps: [],
        has_more: true,
        next_cursor: 'cursor-2',
      }
      const lastPage: InstalledAppListResponse = {
        installed_apps: [],
        has_more: false,
        next_cursor: null,
      }

      expect(options.getNextPageParam(pageWithNext, [pageWithNext], undefined, [undefined])).toBe(
        'cursor-2',
      )
      expect(
        options.getNextPageParam(pageWithNext, [pageWithNext], 'cursor-2', [undefined, 'cursor-2']),
      ).toBeUndefined()
      expect(
        options.getNextPageParam(
          { installed_apps: [], has_more: true, next_cursor: 'cursor-1' },
          [pageWithNext],
          'cursor-2',
          [undefined, 'cursor-1', 'cursor-2'],
        ),
      ).toBeUndefined()
      expect(
        options.getNextPageParam(lastPage, [pageWithNext, lastPage], 'cursor-2', [
          undefined,
          'cursor-2',
        ]),
      ).toBeUndefined()
    })
  })
})
