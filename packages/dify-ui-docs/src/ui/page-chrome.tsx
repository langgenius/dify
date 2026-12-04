import type { NavigationEntry } from '../site/navigation'
import { Button, buttonVariants } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { Link } from '@tanstack/react-router'
import * as React from 'react'
import { adjacentEntries, editUrl, entryLocation } from '../site/links'
import { markdownPath } from '../site/paths'
import { focusRingClassName } from './focus'
import { TextLink } from './link'

const markdownCache = new Map<string, Promise<string>>()

function fetchMarkdown(url: string) {
  let request = markdownCache.get(url)
  if (!request) {
    request = fetch(url).then((response) => {
      if (!response.ok) throw new Error(`${url} responded ${response.status}`)
      return response.text()
    })
    request.catch(() => markdownCache.delete(url))
    markdownCache.set(url, request)
  }
  return request
}

type CopyState = 'idle' | 'copied' | 'failed'

async function copyMarkdown(url: string) {
  try {
    if (typeof ClipboardItem !== 'undefined') {
      const blob = fetchMarkdown(url).then((text) => new Blob([text], { type: 'text/plain' }))
      await navigator.clipboard.write([new ClipboardItem({ 'text/plain': blob })])
    } else {
      await navigator.clipboard.writeText(await fetchMarkdown(url))
    }
    return 'copied' as const
  } catch {
    return 'failed' as const
  }
}

function useCopyPage(url: string) {
  const [state, setState] = React.useState<CopyState>('idle')
  const timeoutRef = React.useRef<ReturnType<typeof setTimeout>>(undefined)
  React.useEffect(() => () => clearTimeout(timeoutRef.current), [])

  const copy = async () => {
    clearTimeout(timeoutRef.current)
    setState(await copyMarkdown(url))
    timeoutRef.current = setTimeout(() => setState('idle'), 2000)
  }

  return { state, copy }
}

const pageActionClassName =
  'group h-auto min-h-7 gap-1.5 rounded-lg px-2 py-1 text-[13px] font-medium text-text-secondary hover:text-text-primary active:bg-state-base-active pointer-coarse:min-h-9'

function PageActions({ entry }: { entry: NavigationEntry }) {
  const url = markdownPath(entry)
  const { state, copy } = useCopyPage(url)
  const prefetch = () => void fetchMarkdown(url).catch(() => {})

  return (
    <div className="-ms-2 mt-4 flex flex-wrap items-center gap-x-1 gap-y-1 print:hidden">
      <Button
        variant="ghost"
        size="small"
        data-copied={state === 'copied' ? '' : undefined}
        className={pageActionClassName}
        onPointerEnter={prefetch}
        onFocus={prefetch}
        onClick={() => void copy()}
      >
        <span
          aria-hidden="true"
          className="grid *:col-start-1 *:row-start-1 *:size-3.5 *:transition-[opacity,scale,filter] *:duration-150 *:ease-out motion-reduce:*:transition-opacity"
        >
          <span className="i-ri-file-copy-line text-text-tertiary group-hover:text-text-secondary in-data-copied:scale-75 in-data-copied:opacity-0 in-data-copied:blur-[2px]" />
          <span className="i-ri-check-line scale-75 text-text-success opacity-0 blur-[2px] in-data-copied:scale-100 in-data-copied:opacity-100 in-data-copied:blur-none" />
        </span>
        {state === 'copied' ? 'Copied' : state === 'failed' ? 'Copy failed' : 'Copy page'}
      </Button>
      <span role="status" className="sr-only">
        {state === 'copied' ? 'Page copied as Markdown' : state === 'failed' ? 'Copy failed' : ''}
      </span>
      <a
        href={url}
        rel="alternate"
        type="text/markdown"
        className={cn(buttonVariants({ variant: 'ghost', size: 'small' }), pageActionClassName)}
      >
        <span
          aria-hidden="true"
          className="i-ri-markdown-line size-3.5 text-text-tertiary group-hover:text-text-secondary"
        />
        View as Markdown
      </a>
    </div>
  )
}

type PageNavLinkProps = {
  direction: 'previous' | 'next'
  entry: NavigationEntry
}

function PageNavLink({ direction, entry }: PageNavLinkProps) {
  const isNext = direction === 'next'
  return (
    <Link
      {...entryLocation(entry)}
      rel={isNext ? 'next' : 'prev'}
      className={cn(
        'flex flex-col gap-1 rounded-xl border border-divider-deep p-4 hover:border-divider-intense hover:bg-state-base-hover active:bg-state-base-active',
        isNext && 'items-end text-end sm:col-start-2',
        focusRingClassName,
      )}
    >
      <span className="docs-label inline-flex items-center gap-1 text-text-tertiary">
        {!isNext && (
          <span
            aria-hidden="true"
            className="i-ri-arrow-left-line size-3.5 shrink-0 rtl:-scale-x-100"
          />
        )}
        {isNext ? 'Next' : 'Previous'}
        {isNext && (
          <span
            aria-hidden="true"
            className="i-ri-arrow-right-line size-3.5 shrink-0 rtl:-scale-x-100"
          />
        )}
      </span>
      <span className="docs-small font-medium text-text-primary">{entry.title}</span>
    </Link>
  )
}

function PageNav({ entry }: { entry: NavigationEntry }) {
  const { previous, next } = adjacentEntries(entry)
  return (
    <footer className="mt-16 flex flex-col gap-6 border-t border-divider-subtle pt-8">
      <nav aria-label="Previous and next pages" className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        {previous && <PageNavLink direction="previous" entry={previous} />}
        {next && <PageNavLink direction="next" entry={next} />}
      </nav>
      <p className="docs-small self-end">
        <TextLink href={editUrl(entry)} className="inline-flex min-h-6 items-center">
          Edit this page on GitHub
        </TextLink>
      </p>
    </footer>
  )
}

export { PageActions, PageNav, PageNavLink }
