import { createFileRoute } from '@tanstack/react-router'
import { docsLlms } from '../collections/source'

export const Route = createFileRoute('/llms-full.txt')({
  server: {
    handlers: {
      GET: async () =>
        (await docsLlms.serve('/llms-full.txt')) ?? new Response('Not found', { status: 404 }),
    },
  },
})
