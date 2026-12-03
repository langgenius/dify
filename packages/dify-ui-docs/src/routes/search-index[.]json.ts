import { createFileRoute } from '@tanstack/react-router'
import { buildSearchIndex } from '../search/build'

export const Route = createFileRoute('/search-index.json')({
  server: {
    handlers: {
      GET: async () => Response.json(await buildSearchIndex()),
    },
  },
})
