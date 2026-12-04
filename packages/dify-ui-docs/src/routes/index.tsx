import { createFileRoute, redirect } from '@tanstack/react-router'
import { entryLocation } from '../site/links'
import { defaultEntry } from '../site/navigation'
import { siteName } from '../site/seo'
import { redirectHead, RedirectPage } from '../ui/redirect-page'

export const Route = createFileRoute('/')({
  beforeLoad: () => {
    if (typeof window !== 'undefined') {
      redirect({ ...entryLocation(defaultEntry), replace: true, throw: true })
    }
  },
  head: () => redirectHead(defaultEntry, siteName),
  component: IndexRedirect,
})

function IndexRedirect() {
  return <RedirectPage entry={defaultEntry} />
}
