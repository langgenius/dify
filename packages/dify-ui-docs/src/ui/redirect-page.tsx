import type { NavigationEntry } from '../site/navigation'
import { pagePath } from '../site/paths'
import { absoluteUrl, formatPageTitle } from '../site/seo'
import { DocsMain } from './layout'
import { TextLink } from './link'

function redirectHead(entry: NavigationEntry, title = formatPageTitle(entry.title)) {
  const target = pagePath(entry)
  return {
    meta: [
      { title },
      { name: 'robots', content: 'noindex' },
      { httpEquiv: 'refresh', content: `0; url=${target}` },
      { property: 'og:title', content: title },
      { property: 'og:url', content: absoluteUrl(target) },
      { name: 'twitter:title', content: title },
    ],
  }
}

function RedirectPage({ entry }: { entry: NavigationEntry }) {
  const target = pagePath(entry)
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
