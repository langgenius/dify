import { createFileRoute } from '@tanstack/react-router'
import { docsLlms } from '../collections/source'

export const Route = createFileRoute('/llms.txt')({
  server: {
    handlers: {
      GET: async () =>
        (await docsLlms.serve('/llms.txt')) ?? new Response('Not found', { status: 404 }),
    },
  },
})
