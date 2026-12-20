import type { SearchRecordKind, SearchResult } from '../../search/types'
import { Autocomplete } from '@base-ui/react/autocomplete'
import { cn } from '@langgenius/dify-ui/cn'
import { useHighlightQuery } from 'fumadocs-core/search/client'
import { isModifiedClick } from '../link-click'

const kindIcon: Record<SearchRecordKind, string> = {
  page: 'i-ri-file-text-line',
  heading: 'i-ri-hashtag',
  text: 'i-ri-align-left',
}

type SearchResultItemProps = {
  item: SearchResult
  query: string
  variant?: 'desktop' | 'mobile'
  onNavigate: (url: string) => void
}

function SearchResultItem({ item, query, variant = 'desktop', onNavigate }: SearchResultItemProps) {
  const mobile = variant === 'mobile'
  const highlightRef = useHighlightQuery(query)

  return (
    <Autocomplete.Item
      value={item}
      render={
        <a
          href={item.url}
          tabIndex={-1}
          onClick={(event) => {
            if (isModifiedClick(event)) return
            event.preventDefault()
            onNavigate(item.url)
          }}
        />
      }
      className={cn(
        'group/item flex scroll-my-2 items-center gap-3 outline-hidden select-none',
        'data-highlighted:bg-state-base-hover data-highlighted:active:bg-state-base-active',
        'forced-colors:data-highlighted:outline-2 forced-colors:data-highlighted:-outline-offset-2 forced-colors:data-highlighted:outline-[Highlight] forced-colors:data-highlighted:outline-solid',
        mobile
          ? 'min-h-11 touch-manipulation rounded-xl px-3 py-2 [-webkit-tap-highlight-color:transparent] active:bg-state-base-active'
          : 'min-h-10 rounded-lg px-2 py-1.5',
      )}
    >
      <span
        aria-hidden="true"
        className={cn(
          'flex shrink-0 items-center justify-center rounded-md border-[0.5px] border-divider-subtle bg-background-default-subtle text-text-tertiary',
          'group-data-highlighted/item:border-components-panel-border group-data-highlighted/item:bg-components-panel-bg group-data-highlighted/item:text-text-secondary group-data-highlighted/item:shadow-xs',
          mobile ? 'size-8 rounded-lg' : 'size-7',
        )}
      >
        <span className={cn(kindIcon[item.kind], 'size-4')} />
      </span>
      <span
        key={`${item.id}:${query}`}
        ref={highlightRef}
        className={cn('flex min-w-0 flex-1 flex-col', mobile && 'gap-0.5')}
      >
        <span className="truncate system-sm-medium text-text-primary">{item.title}</span>
        {item.excerpt !== '' && (
          <span className="truncate system-xs-regular text-text-tertiary">{item.excerpt}</span>
        )}
      </span>
      {!mobile && (
        <span
          aria-hidden="true"
          className="i-ri-corner-down-left-line size-4 shrink-0 text-text-quaternary opacity-0 group-data-highlighted/item:opacity-100 max-sm:hidden"
        />
      )}
    </Autocomplete.Item>
  )
}

export { SearchResultItem }
