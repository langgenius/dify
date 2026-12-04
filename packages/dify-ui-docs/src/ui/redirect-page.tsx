import type { NavigationEntry } from '../site/navigation'
import { useNavigate } from '@tanstack/react-router'
import * as React from 'react'
import { entryLocation } from '../site/links'
import { pagePath } from '../site/paths'
import { absoluteUrl, formatPageTitle } from '../site/seo'
import { DocsMain } from './layout'
import { TextLink } from './link'

function redirectHead(entry: NavigationEntry, title = formatPageTitle(entry.title)) {
  const target = pagePath(entry)
  const canonicalUrl = absoluteUrl(target)
  return {
    meta: [
      { title },
      { name: 'robots', content: 'noindex' },
      { httpEquiv: 'refresh', content: `0; url=${target}` },
      { property: 'og:title', content: title },
      { property: 'og:url', content: canonicalUrl },
      { name: 'twitter:title', content: title },
    ],
    links: [{ rel: 'canonical', href: canonicalUrl }],
  }
}

function RedirectPage({ entry }: { entry: NavigationEntry }) {
  const navigate = useNavigate()
  const target = pagePath(entry)

  React.useEffect(() => {
    void navigate({ ...entryLocation(entry), replace: true })
  }, [entry, navigate])

  return (
    <DocsMain>
      <article className="docs-prose pt-8 pb-24 lg:pt-12">
        <header className="mb-7">
          <h1 tabIndex={-1} className="docs-title text-text-primary outline-hidden">
            {entry.title}
          </h1>
          <p className="docs-lead mt-3 text-text-tertiary">
            Redirecting to <TextLink href={target}>{entry.title}</TextLink>…
          </p>
        </header>
      </article>
    </DocsMain>
  )
}

export { redirectHead, RedirectPage }
