import type { AdvancedIndex, AdvancedOptions } from 'fumadocs-core/search/server'
import { createFileRoute } from '@tanstack/react-router'
import { createSearchAPI } from 'fumadocs-core/search/server'
import { source } from '../collections/source'
import { docsComponents } from '../mdx/components'
import {
  contentOnlyEnglishTokenizer,
  countSearchDocuments,
  shapeStructuredData,
} from '../search/index-data'
import { findNavigationEntry } from '../site/navigation'

type StaticAdvancedOptions = AdvancedOptions & {
  freeze?: { threshold: number }
}

async function buildSearchIndexes(): Promise<AdvancedIndex[]> {
  return Promise.all(
    source.getPages().map(async (page) => {
      const rendered = source.getPage(page.slugs, { props: { components: docsComponents } }) ?? page
      const [section = '', slug = ''] = page.slugs
      const sectionTitle = findNavigationEntry(section, slug)?.sectionTitle
      return {
        id: page.url,
        title: page.data.title,
        description: page.data.description,
        url: page.url,
        breadcrumbs: sectionTitle ? [sectionTitle] : [],
        structuredData: shapeStructuredData(page.url, await rendered.data.structuredData()),
      }
    }),
  )
}

async function createSearchServer() {
  const indexes = await buildSearchIndexes()
  const options: StaticAdvancedOptions = {
    indexes,
    sort: { enabled: false },
    tokenizer: contentOnlyEnglishTokenizer,
    // Freeze once, after the complete static database has been inserted.
    freeze: { threshold: Math.max(1, countSearchDocuments(indexes)) },
  }
  return createSearchAPI('advanced', options)
}

let searchServerPromise: ReturnType<typeof createSearchServer> | undefined

function getSearchServer() {
  if (import.meta.env.DEV) return createSearchServer()
  searchServerPromise ??= createSearchServer()
  return searchServerPromise
}

export const Route = createFileRoute('/search-index.json')({
  server: {
    handlers: {
      GET: async () => (await getSearchServer()).staticGET(),
    },
  },
})
