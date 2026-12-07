import type * as React from 'react'
import type { ReleaseEntry } from '../data/releases'
import { cn } from '@langgenius/dify-ui/cn'
import { asMarkdown } from 'fumadocs-core/server'
import { releasesToMarkdown } from '../pipeline/releases-markdown'
import { inlineToMarkdown } from '../pipeline/rich-text'
import { npmVersionUrl } from '../site/links'
import { focusRingClassName } from './focus'
import { RichTextInlineView, RichTextView } from './rich-text'

const releaseDateFormatter = new Intl.DateTimeFormat('en-US', {
  month: 'short',
  day: 'numeric',
  year: 'numeric',
  timeZone: 'UTC',
})

function formatReleaseDate(isoDate: string) {
  const parsed = new Date(`${isoDate}T00:00:00Z`)
  return Number.isNaN(parsed.getTime()) ? isoDate : releaseDateFormatter.format(parsed)
}

type ReleaseItemProps = {
  release: ReleaseEntry
  latest?: boolean
  children?: React.ReactNode
}

function ReleaseItem({ release, latest = false, children }: ReleaseItemProps) {
  return (
    <section
      data-release={release.version}
      className="grid grid-cols-1 gap-x-8 gap-y-3 border-b border-divider-subtle py-7 first:pt-6 last:border-b-0 sm:grid-cols-[10rem_minmax(0,1fr)]"
    >
      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1.5 sm:sticky sm:top-[calc(var(--docs-header-height)+1.5rem)] sm:flex-col sm:items-start sm:self-start">
        <div className="flex items-center gap-2 [&_h2]:m-0 [&_h2]:font-mono [&_h2]:text-lg [&_h2]:leading-7 [&_h2]:font-semibold [&_h2]:tracking-tight [&_h2]:text-text-primary [&_h2]:tabular-nums">
          {children}
          {latest && (
            <span className="inline-flex h-5 items-center rounded-full bg-state-accent-active px-2 text-[11px] leading-none font-medium text-text-accent select-none">
              Latest
            </span>
          )}
        </div>
        <div className="flex items-center gap-3 sm:flex-col sm:items-start sm:gap-1">
          {release.date && (
            <time dateTime={release.date} className="docs-small text-text-tertiary tabular-nums">
              {formatReleaseDate(release.date)}
            </time>
          )}
          <a
            href={npmVersionUrl(release.version)}
            className={cn(
              'group docs-small inline-flex items-center gap-1 rounded-xs text-text-tertiary transition-colors hover:text-text-primary',
              focusRingClassName,
            )}
          >
            <span aria-hidden="true" className="i-ri-npmjs-line size-3.5 shrink-0" />
            <span>
              npm<span className="sr-only"> version {release.version}</span>
            </span>
            <span
              aria-hidden="true"
              className="i-ri-arrow-right-up-line size-3 shrink-0 text-text-quaternary transition-colors group-hover:text-text-secondary rtl:-scale-x-100"
            />
          </a>
        </div>
      </div>
      <div className="min-w-0 space-y-4">
        {release.sections.map((section, sectionIndex) => (
          <div key={section.heading ?? sectionIndex} className="space-y-2.5">
            {section.heading && (
              <h3 className="docs-label text-text-tertiary">{section.heading}</h3>
            )}
            {section.paragraphs.length > 0 && (
              <div className="space-y-3 text-text-secondary">
                <RichTextView value={section.paragraphs} />
              </div>
            )}
            {section.items.length > 0 && (
              <ul className="space-y-2.5 text-text-secondary">
                {section.items.map((item) => (
                  <li
                    key={inlineToMarkdown(item)}
                    className="relative ps-4 before:absolute before:start-0 before:top-[0.65em] before:size-1.5 before:rounded-full before:bg-divider-intense"
                  >
                    <RichTextInlineView value={item} />
                  </li>
                ))}
              </ul>
            )}
          </div>
        ))}
      </div>
    </section>
  )
}

type ReleaseListProps = {
  releases?: ReleaseEntry[]
  children?: React.ReactNode
}

function ReleaseList({ releases = [], children }: ReleaseListProps) {
  const target = asMarkdown()
  if (target === 'search') return null
  if (target === 'markdown') return releasesToMarkdown(releases)
  return (
    <div data-block="" className="mt-8 border-t border-divider-subtle">
      {children}
    </div>
  )
}

export { ReleaseItem, ReleaseList }
export type { ReleaseItemProps, ReleaseListProps }
