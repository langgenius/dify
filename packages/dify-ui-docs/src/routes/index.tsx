import { createFileRoute, redirect } from '@tanstack/react-router'
import { entryLocation } from '../site/links'
import { defaultEntry } from '../site/navigation'
import { redirectHead, RedirectPage } from '../ui/redirect-page'

export const Route = createFileRoute('/')({
  beforeLoad: () => {
    if (typeof window !== 'undefined') {
      redirect({ ...entryLocation(defaultEntry), replace: true, throw: true })
    }
  },
  head: () => redirectHead(defaultEntry, 'Dify UI'),
  component: IndexRedirect,
})

function IndexRedirect() {
  return <RedirectPage entry={defaultEntry} />
}
