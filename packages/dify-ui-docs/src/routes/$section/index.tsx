import { createFileRoute } from '@tanstack/react-router'
import { findSectionFirstEntry } from '../../site/navigation'
import { formatPageTitle } from '../../site/seo'
import { redirectHead, RedirectPage } from '../../ui/redirect-page'

export const Route = createFileRoute('/$section/')({
  params: {
    parse: ({ section }) => (findSectionFirstEntry(section) ? { section } : false),
    stringify: ({ section }) => ({ section }),
  },
  head: ({ params }) => {
    const entry = findSectionFirstEntry(params.section)
    return entry ? redirectHead(entry, formatPageTitle(entry.sectionTitle)) : {}
  },
  component: SectionRedirect,
})

function SectionRedirect() {
  const { section } = Route.useParams()
  const entry = findSectionFirstEntry(section)
  if (!entry) return null
  return <RedirectPage entry={entry} />
}
