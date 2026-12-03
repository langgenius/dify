import type { NavigationEntry } from '../site/navigation'
import {
  Breadcrumb,
  BreadcrumbItem,
  BreadcrumbLink,
  BreadcrumbList,
  BreadcrumbPage,
  BreadcrumbSeparator,
} from '@langgenius/dify-ui/breadcrumb'
import { Button, buttonVariants } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Menu, MenuContent, MenuItem, MenuLinkItem, MenuTrigger } from '@langgenius/dify-ui/menu'
import { Link } from '@tanstack/react-router'
import * as React from 'react'
import { adjacentEntries, editUrl, entryLocation } from '../site/links'
import { navigationEntries } from '../site/navigation'
import { markdownPath } from '../site/paths'
import { showCopyToast, writeClipboard } from './copy-button'
import { focusRingClassName } from './focus'
import { TextLink } from './link'

function PageBreadcrumb({ entry }: { entry: NavigationEntry }) {
  const first = navigationEntries.find((candidate) => candidate.section === entry.section)
  return (
    <Breadcrumb aria-label="Breadcrumb" className="min-w-0">
      <BreadcrumbList className="docs-small">
        <BreadcrumbItem>
          {first ? (
            <BreadcrumbLink render={<Link {...entryLocation(first)} />}>
              {entry.sectionTitle}
            </BreadcrumbLink>
          ) : (
            entry.sectionTitle
          )}
        </BreadcrumbItem>
        <BreadcrumbSeparator />
        <BreadcrumbItem>
          <BreadcrumbPage>{entry.title}</BreadcrumbPage>
        </BreadcrumbItem>
      </BreadcrumbList>
    </Breadcrumb>
  )
}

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

type CopyState = 'idle' | 'loading' | 'copied' | 'failed'

function useCopyPage(url: string) {
  const [state, setState] = React.useState<CopyState>('idle')
  const timeoutRef = React.useRef<ReturnType<typeof setTimeout>>(undefined)
  React.useEffect(() => () => clearTimeout(timeoutRef.current), [])

  const copy = async (anchor: Element | null) => {
    clearTimeout(timeoutRef.current)
    setState('loading')
    const result = await writeClipboard(() => fetchMarkdown(url))
    setState(result)
    showCopyToast(anchor, result === 'copied' ? 'Page copied as Markdown' : 'Copy failed')
    timeoutRef.current = setTimeout(() => setState('idle'), 2000)
  }

  return { state, copy }
}

function PageActions({ entry }: { entry: NavigationEntry }) {
  const url = markdownPath(entry)
  const { state, copy } = useCopyPage(url)
  const buttonRef = React.useRef<HTMLButtonElement>(null)
  const menuTriggerRef = React.useRef<HTMLButtonElement>(null)
  const label = state === 'copied' ? 'Copied' : state === 'failed' ? 'Copy failed' : 'Copy page'

  return (
    <React.Fragment>
      <div className="flex shrink-0 items-center gap-1 max-sm:hidden">
        <Button
          ref={buttonRef}
          variant="secondary"
          size="small"
          loading={state === 'loading'}
          onClick={() => void copy(buttonRef.current)}
        >
          <span
            aria-hidden="true"
            className={cn(
              'size-3.5',
              state === 'copied' ? 'i-ri-check-line' : 'i-ri-file-copy-line',
            )}
          />
          {label}
        </Button>
        <a href={url} className={buttonVariants({ variant: 'ghost', size: 'small' })}>
          <span aria-hidden="true" className="i-ri-markdown-line size-3.5" />
          View as Markdown
        </a>
      </div>
      <Menu>
        <MenuTrigger
          ref={menuTriggerRef}
          className="sm:hidden"
          render={
            <IconButton
              aria-label="Page actions"
              className="data-popup-open:bg-state-base-hover data-popup-open:text-text-secondary"
            >
              <span aria-hidden="true" className="i-ri-more-line size-4" />
            </IconButton>
          }
        />
        <MenuContent align="end">
          <MenuItem closeOnClick={false} onClick={() => void copy(menuTriggerRef.current)}>
            <span aria-hidden="true" className="i-ri-file-copy-line size-4" />
            {label}
          </MenuItem>
          <MenuLinkItem href={url}>
            <span aria-hidden="true" className="i-ri-markdown-line size-4" />
            View as Markdown
          </MenuLinkItem>
        </MenuContent>
      </Menu>
    </React.Fragment>
  )
}

function PageHeaderBar({ entry }: { entry: NavigationEntry }) {
  return (
    <div className="mb-6 flex min-h-8 items-center justify-between gap-4">
      <PageBreadcrumb entry={entry} />
      <PageActions entry={entry} />
    </div>
  )
}

type PageNavLinkProps = {
  direction: 'previous' | 'next'
  entry: NavigationEntry
}

function PageNavLink({ direction, entry }: PageNavLinkProps) {
  return (
    <Link
      {...entryLocation(entry)}
      rel={direction === 'previous' ? 'prev' : 'next'}
      className={cn(
        'flex flex-col gap-1 rounded-xl border border-divider-regular p-4 hover:bg-state-base-hover',
        direction === 'next' && 'col-start-2 items-end text-end',
        focusRingClassName,
      )}
    >
      <span className="docs-label text-text-tertiary">
        {direction === 'previous' ? 'Previous' : 'Next'}
      </span>
      <span className="docs-small font-medium text-text-primary">{entry.title}</span>
    </Link>
  )
}

function PageNav({ entry }: { entry: NavigationEntry }) {
  const { previous, next } = adjacentEntries(entry)
  return (
    <footer className="mt-16 flex flex-col gap-6 border-t border-divider-subtle pt-8">
      <nav aria-label="Previous and next pages" className="grid grid-cols-2 gap-4">
        {previous && <PageNavLink direction="previous" entry={previous} />}
        {next && <PageNavLink direction="next" entry={next} />}
      </nav>
      <p className="docs-small self-end">
        <TextLink href={editUrl(entry)}>Edit this page on GitHub</TextLink>
      </p>
    </footer>
  )
}

export { PageBreadcrumb, PageHeaderBar, PageNav, PageNavLink }
