import type { NavigationEntry } from '../site/navigation'
import { Button, buttonVariants } from '@langgenius/dify-ui/button'
import { DialogTrigger } from '@langgenius/dify-ui/dialog'
import { Link, useLocation } from '@tanstack/react-router'
import * as React from 'react'
import { entryLocation } from '../site/links'
import { defaultEntry, navigationEntries } from '../site/navigation'
import { pagePath } from '../site/paths'
import { InlineCode } from './inline-code'
import { DocsMain } from './layout'
import { TextLink } from './link'
import { searchHandle } from './search'

function subscribeNoop() {
  return () => {}
}

function getClientHydrated() {
  return true
}

function getServerHydrated() {
  return false
}

function useHydrated() {
  return React.useSyncExternalStore(subscribeNoop, getClientHydrated, getServerHydrated)
}

function editDistance(a: string, b: string) {
  let previous = Array.from({ length: b.length + 1 }, (_, index) => index)
  for (let i = 1; i <= a.length; i++) {
    const current = [i]
    for (let j = 1; j <= b.length; j++) {
      const substitution = (previous[j - 1] ?? 0) + (a[i - 1] === b[j - 1] ? 0 : 1)
      current[j] = Math.min((previous[j] ?? 0) + 1, (current[j - 1] ?? 0) + 1, substitution)
    }
    previous = current
  }
  return previous[b.length] ?? 0
}

function suggestPages(pathname: string): NavigationEntry[] {
  const last = pathname.replace(/\/+$/, '').split('/').at(-1)?.toLowerCase() ?? ''
  if (!last) return []
  return navigationEntries
    .filter(
      (entry) =>
        editDistance(entry.slug, last) <= 2 ||
        entry.slug.includes(last) ||
        last.includes(entry.slug),
    )
    .slice(0, 3)
}

function NotFoundPage() {
  const hydrated = useHydrated()
  const pathname = useLocation({ select: (location) => location.pathname })
  const suggestions = hydrated ? suggestPages(pathname) : []
  return (
    <DocsMain>
      <article className="docs-prose pt-8 pb-24 lg:pt-12">
        <header className="mb-7">
          <h1 tabIndex={-1} className="docs-title text-text-primary outline-hidden">
            Page not found
          </h1>
        </header>
        <p>
          {hydrated ? (
            <React.Fragment>
              The page <InlineCode>{pathname}</InlineCode> doesn&apos;t exist.
            </React.Fragment>
          ) : (
            "This page doesn't exist."
          )}{' '}
          It may have moved or been renamed.
        </p>
        {suggestions.length > 0 && (
          <p>
            Did you mean{' '}
            {suggestions.map((entry, index) => (
              <span key={pagePath(entry)}>
                {index > 0 && (index === suggestions.length - 1 ? ' or ' : ', ')}
                <TextLink href={pagePath(entry)}>{entry.title}</TextLink>
              </span>
            ))}
            ?
          </p>
        )}
        <div className="mt-8 flex flex-wrap gap-3">
          <Link {...entryLocation(defaultEntry)} className={buttonVariants({ variant: 'primary' })}>
            Go to overview
          </Link>
          <DialogTrigger handle={searchHandle} render={<Button variant="secondary" />}>
            Search docs
          </DialogTrigger>
        </div>
      </article>
    </DocsMain>
  )
}

export { NotFoundPage }
