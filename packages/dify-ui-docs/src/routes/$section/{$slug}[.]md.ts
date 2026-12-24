import { createFileRoute } from '@tanstack/react-router'
import { docsLlms } from '../../collections/source'

export const Route = createFileRoute('/$section/{$slug}.md')({
  server: {
    handlers: {
      GET: async ({ params }) =>
        (await docsLlms.serve(`/${params.section}/${params.slug}.md`)) ??
        new Response('Not found', { status: 404 }),
    },
  },
})
