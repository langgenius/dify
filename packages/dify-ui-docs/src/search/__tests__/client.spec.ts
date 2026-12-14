import type { SearchResultItem } from 'fumadocs-core/search/client'
import { createSearchAPI } from 'fumadocs-core/search/server'
import { describe, expect, it } from 'vite-plus/test'
import { groupSearchResults, searchQueryOptions } from '../client'

describe('groupSearchResults', () => {
  it('groups official search results by page, folds page descriptions, and preserves the engine ranking', async () => {
    const api = createSearchAPI('advanced', {
      language: 'english',
      search: searchQueryOptions,
      indexes: [
        {
          id: '/guides/forms',
          url: '/guides/forms',
          title: 'Forms',
          breadcrumbs: ['Dify UI', 'Guides'],
          description: 'Submit boundaries and button controls.',
          structuredData: {
            headings: [{ id: 'submit-boundary', content: 'Submit boundary' }],
            contents: [
              {
                heading: 'submit-boundary',
                content: 'Set Button submit buttons to type="submit" explicitly.',
              },
            ],
          },
        },
        {
          id: '/components/button',
          url: '/components/button',
          title: 'Button',
          breadcrumbs: ['Dify UI', 'Components'],
          description: 'A button triggers an action.',
          structuredData: {
            headings: [{ id: 'sizes', content: 'Sizes' }],
            contents: [
              {
                heading: 'button-loading',
                content: 'Button loading: Shows a spinner while pending.',
              },
            ],
          },
        },
      ],
    })

    const raw = await api.search('button')
    const items: SearchResultItem[] = raw.map((record) => ({
      ...record,
      hastContent: { type: 'root', children: [{ type: 'text', value: record.content }] },
    }))
    const groups = groupSearchResults(items, 'button')

    expect(groups.map((group) => group.id)).toEqual(
      raw.filter((record) => record.type === 'page').map((record) => record.url),
    )
    const button = groups.find((group) => group.label === 'Button')
    expect(button?.meta).toBe('Components')
    expect(button?.items[0]?.excerpt).toBe('A button triggers an action.')
    expect(groups.some((group) => group.label === 'Forms')).toBe(true)
  })
})
