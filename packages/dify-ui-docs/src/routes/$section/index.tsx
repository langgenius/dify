import { createFileRoute, redirect } from '@tanstack/react-router'
import { findSectionFirstEntry } from '../../site/navigation'

export const Route = createFileRoute('/$section/')({
  params: {
    parse: ({ section }) => {
      const entry = findSectionFirstEntry(section)
      return entry ? { section: entry.section } : false
    },
    stringify: ({ section }) => ({ section }),
  },
  beforeLoad: ({ params }) => {
    const entry = findSectionFirstEntry(params.section)
    if (!entry) return
    redirect({
      to: '/$section/$slug',
      params: { section: entry.section, slug: entry.slug },
      throw: true,
    })
  },
})
