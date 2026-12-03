import type { SearchRecordKind, SearchResult } from '../../search/types'
import { Autocomplete } from '@base-ui/react/autocomplete'
import { cn } from '@langgenius/dify-ui/cn'
import * as React from 'react'
import { highlightRanges } from '../../search/query'

const kindIcon: Record<SearchRecordKind, string> = {
  page: 'i-ri-file-text-line',
  heading: 'i-ri-hashtag',
  part: 'i-ri-shapes-line',
  prop: 'i-ri-brackets-line',
}

function Highlighted({ text, query }: { text: string; query: string }) {
  const ranges = highlightRanges(text, query)
  if (ranges.length === 0) return text
  const parts: React.ReactNode[] = []
  let cursor = 0
  for (const [start, end] of ranges) {
    if (start > cursor) parts.push(text.slice(cursor, start))
    parts.push(
      <mark key={start} className="bg-transparent text-text-accent">
        {text.slice(start, end)}
      </mark>,
    )
    cursor = end
  }
  if (cursor < text.length) parts.push(text.slice(cursor))
  return parts
}

function isPlainClick(event: React.MouseEvent) {
  return event.button === 0 && !event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey
}

type SearchResultItemProps = {
  item: SearchResult
  query: string
  onNavigate: (url: string) => void
}

function SearchResultItem({ item, query, onNavigate }: SearchResultItemProps) {
  return (
    <Autocomplete.Item
      value={item}
      render={
        <a
          href={item.url}
          tabIndex={-1}
          onClick={(event) => {
            if (!isPlainClick(event)) return
            event.preventDefault()
            onNavigate(item.url)
          }}
        />
      }
      className="group/item flex min-h-10 scroll-my-2 items-center gap-3 rounded-lg px-2 py-1.5 outline-hidden select-none data-highlighted:bg-state-base-hover data-highlighted:active:bg-state-base-active forced-colors:data-highlighted:outline-2 forced-colors:data-highlighted:-outline-offset-2 forced-colors:data-highlighted:outline-[Highlight] forced-colors:data-highlighted:outline-solid"
    >
      <span
        aria-hidden="true"
        className="flex size-7 shrink-0 items-center justify-center rounded-md border-[0.5px] border-divider-subtle bg-background-default-subtle text-text-tertiary group-data-highlighted/item:border-components-panel-border group-data-highlighted/item:bg-components-panel-bg group-data-highlighted/item:text-text-secondary group-data-highlighted/item:shadow-xs"
      >
        <span className={cn(kindIcon[item.kind], 'size-4')} />
      </span>
      <span className="flex min-w-0 flex-1 flex-col">
        <span className="flex min-w-0 items-center system-sm-medium text-text-primary">
          {item.parents.map((parent) => (
            <React.Fragment key={parent}>
              <span className="shrink-0 text-text-tertiary">{parent}</span>
              <span
                aria-hidden="true"
                className="i-ri-arrow-right-s-line size-3.5 shrink-0 text-text-quaternary"
              />
              <span className="sr-only">, </span>
            </React.Fragment>
          ))}
          <span className="truncate">
            <Highlighted text={item.title} query={query} />
          </span>
        </span>
        {(item.excerpt !== '' || item.inherited) && (
          <span className="truncate system-xs-regular text-text-tertiary">
            {item.excerpt === '' ? (
              'Inherited from Base UI'
            ) : (
              <Highlighted text={item.excerpt} query={query} />
            )}
          </span>
        )}
      </span>
      <span
        aria-hidden="true"
        className="i-ri-corner-down-left-line size-4 shrink-0 text-text-quaternary opacity-0 group-data-highlighted/item:opacity-100 max-sm:hidden"
      />
    </Autocomplete.Item>
  )
}

export { SearchResultItem }
