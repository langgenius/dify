import { createFileRoute } from '@tanstack/react-router'
import { search } from '../collections/server'

export const Route = createFileRoute('/search.json')({
  server: {
    handlers: {
      GET: () => search.staticGET(),
    },
  },
})
