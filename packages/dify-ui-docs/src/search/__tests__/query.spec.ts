import { createSearchAPI } from 'fumadocs-core/search/server'
import { afterEach, describe, expect, it, vi } from 'vite-plus/test'
import { searchDocs } from '../query'

const index = createSearchAPI('advanced', {
  indexes: [
    {
      id: '/components/dialog',
      url: '/components/dialog',
      title: 'Dialog',
      description: 'A modal surface for a focused task.',
      structuredData: {
        headings: [{ id: 'scrolling-body', content: 'Scrolling body' }],
        contents: [],
      },
    },
  ],
})

describe('searchDocs', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('loads the exported index once and matches titles and headings', async () => {
    const fetch = vi.fn(async (input: string) => {
      expect(input).toBe('/search.json')
      return index.staticGET()
    })
    vi.stubGlobal('fetch', fetch)

    expect((await searchDocs('dialog')).map((result) => result.url)).toContain('/components/dialog')
    expect((await searchDocs('scrolling')).map((result) => result.url)).toContain(
      '/components/dialog#scrolling-body',
    )
    expect(fetch).toHaveBeenCalledTimes(1)
  })
})
