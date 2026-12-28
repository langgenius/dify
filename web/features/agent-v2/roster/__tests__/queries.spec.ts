// @vitest-environment node

import { consoleQuery } from '@/service/console'
import {
  buildDifyRosterQueryInput,
  difyRosterInfiniteOptions,
  parseDifyRosterUrlQuery,
} from '../queries'

describe('agent roster queries', () => {
  it('builds default Dify roster infinite options matching consoleQuery', () => {
    const parsed = parseDifyRosterUrlQuery()
    const options = difyRosterInfiniteOptions(parsed)

    expect(options.queryKey).toEqual(
      consoleQuery.agent.get.infiniteOptions({
        input: (pageParam) => ({
          query: {
            page: Number(pageParam),
            limit: 30,
            sort_by: 'last_modified',
          },
        }),
        getNextPageParam: (lastPage) => (lastPage.has_more ? lastPage.page + 1 : undefined),
        initialPageParam: 1,
      }).queryKey,
    )
  })

  it('parses Dify roster filter query params identically to roster parsers', () => {
    const tag1 = '11111111-1111-4111-8111-111111111111'
    const tag2 = '22222222-2222-4222-8222-222222222222'
    const parsed = parseDifyRosterUrlQuery(
      `keyword=support&tag_ids=${tag1.toUpperCase()};invalid;${tag2}&created_by_me=true&filter=published&sort_by=recently_created`,
    )
    expect(buildDifyRosterQueryInput(1, parsed)).toEqual({
      query: {
        page: 1,
        limit: 30,
        sort_by: 'recently_created',
        name: 'support',
        tag_ids: [tag1, tag2],
        is_created_by_me: true,
        publication_status: 'published',
      },
    })
  })
})
