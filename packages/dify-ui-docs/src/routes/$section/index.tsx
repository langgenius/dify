import { createFileRoute, notFound, redirect } from '@tanstack/react-router'
import { entryLocation } from '../../site/links'
import { findSectionFirstEntry, isSectionId } from '../../site/navigation'
import { formatPageTitle } from '../../site/seo'
import { redirectHead, RedirectPage } from '../../ui/redirect-page'

export const Route = createFileRoute('/$section/')({
  params: {
    parse: ({ section }) =>
      isSectionId(section) && findSectionFirstEntry(section) ? { section } : false,
    stringify: ({ section }) => ({ section }),
  },
  beforeLoad: ({ params }) => {
    const entry = findSectionFirstEntry(params.section)
    if (!entry) notFound({ throw: true })
    if (typeof window !== 'undefined' && entry) {
      redirect({ ...entryLocation(entry), replace: true, throw: true })
    }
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
