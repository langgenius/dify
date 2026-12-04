import { createFileRoute } from '@tanstack/react-router'
import { defaultEntry } from '../site/navigation'
import { siteName } from '../site/seo'
import { redirectHead, RedirectPage } from '../ui/redirect-page'

export const Route = createFileRoute('/')({
  head: () => redirectHead(defaultEntry, siteName),
  component: IndexRedirect,
})

function IndexRedirect() {
  return <RedirectPage entry={defaultEntry} />
}
