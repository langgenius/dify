import { createFileRoute, redirect } from '@tanstack/react-router'
import { defaultEntry } from '../site/navigation'

export const Route = createFileRoute('/')({
  beforeLoad: () => {
    redirect({
      to: '/$section/$slug',
      params: { section: defaultEntry.section, slug: defaultEntry.slug },
      throw: true,
    })
  },
})
