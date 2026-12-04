import { createFileRoute } from '@tanstack/react-router'
import { createFromSource } from 'fumadocs-core/search/server'
import { source } from '../collections/source'
import { docsComponents } from '../mdx/components'

function createSearchServer() {
  return createFromSource(source, {
    language: 'english',
    buildIndex: async (page) => {
      const rendered = source.getPage(page.slugs, { props: { components: docsComponents } }) ?? page
      return {
        id: page.url,
        title: page.data.title,
        description: page.data.description,
        url: page.url,
        structuredData: await rendered.data.structuredData(),
      }
    },
  })
}

const searchServer = createSearchServer()

export const Route = createFileRoute('/search-index.json')({
  server: {
    handlers: {
      GET: () => (import.meta.env.DEV ? createSearchServer() : searchServer).staticGET(),
    },
  },
})
