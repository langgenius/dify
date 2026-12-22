import { createFileRoute } from '@tanstack/react-router'
import { defaultEntry, sectionFirstEntries } from '../site/navigation'
import { renderRedirects } from '../site/paths'

export const Route = createFileRoute('/_redirects')({
  server: {
    handlers: {
      GET: () =>
        new Response(renderRedirects({ defaultEntry, sectionFirstEntries }), {
          headers: { 'Content-Type': 'text/plain; charset=utf-8' },
        }),
    },
  },
})
