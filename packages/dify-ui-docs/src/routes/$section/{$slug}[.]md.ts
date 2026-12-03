import { createFileRoute } from '@tanstack/react-router'
import { renderPageMarkdown } from '../../collections/server'
import { findNavigationEntry } from '../../site/navigation'

export const Route = createFileRoute('/$section/{$slug}.md')({
  server: {
    handlers: {
      GET: async ({ params }) => {
        const entry = findNavigationEntry(params.section, params.slug)
        if (!entry) return new Response('Not found', { status: 404 })
        return new Response(await renderPageMarkdown(entry), {
          headers: { 'content-type': 'text/markdown; charset=utf-8' },
        })
      },
    },
  },
})
