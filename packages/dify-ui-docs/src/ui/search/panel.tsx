import type { SearchResult, SearchResultGroup } from '../../search/types'
import { Autocomplete } from '@base-ui/react/autocomplete'
import { DialogClose } from '@langgenius/dify-ui/dialog'
import { Kbd, KbdGroup } from '@langgenius/dify-ui/kbd'
import * as React from 'react'
import { useStaticDocsSearch } from '../../search/client'
import { findNavigationEntry } from '../../site/navigation'
import { pagePath } from '../../site/paths'
import { insetFocusRingClassName } from '../focus'
import { textLinkClassName } from '../link'
import { isComposing } from '../search'
import { PlatformModifier } from './platform-modifier'
import { SearchResultItem } from './result'
import { StateMessage } from './state-message'

const suggestions = [
  { label: 'Get started', pages: ['get-started/overview', 'get-started/installation'] },
  {
    label: 'Popular components',
    pages: ['components/button', 'components/dialog', 'components/select', 'components/menu'],
  },
  { label: 'Guides', pages: ['guides/styling', 'guides/overlays', 'guides/forms'] },
]

const suggestedGroups: SearchResultGroup[] = suggestions.map(({ label, pages }) => ({
  id: label,
  label,
  meta: '',
  items: pages.flatMap((key) => {
    const [section = '', slug = ''] = key.split('/')
    const entry = findNavigationEntry(section, slug)
    if (!entry) return []
    const url = pagePath(entry)
    return {
      id: url,
      url,
      kind: 'page',
      title: entry.title,
      parents: [],
      excerpt: '',
      inherited: false,
    } satisfies SearchResult
  }),
}))

type SearchPanelProps = {
  inputRef: React.RefObject<HTMLInputElement | null>
  onClose: () => void
  onNavigate: (url: string) => void
}

function SearchPanel({ inputRef, onClose, onNavigate }: SearchPanelProps) {
  const [query, setQuery] = React.useState('')
  const highlightedRef = React.useRef<SearchResult | undefined>(undefined)
  const { trimmed, results, noResults, isLoadingSlow, isError, status, retry } =
    useStaticDocsSearch(query)

  let groups: SearchResultGroup[] = []
  if (trimmed === '') groups = suggestedGroups
  else if (results) groups = results

  React.useEffect(() => {
    if (document.activeElement !== inputRef.current) {
      inputRef.current?.focus({ preventScroll: true })
    }
  }, [inputRef])

  return (
    <Autocomplete.Root
      items={groups}
      inline
      open
      autoHighlight="always"
      keepHighlight
      filter={null}
      value={query}
      onValueChange={setQuery}
      itemToStringValue={(item: SearchResult) => item.title}
      onItemHighlighted={(item: SearchResult | undefined) => {
        highlightedRef.current = item
      }}
      onOpenChange={(open, details) => {
        if (!open && details.reason === 'escape-key') onClose()
      }}
    >
      <div className="flex h-14 shrink-0 items-center gap-3 border-b border-divider-subtle ps-4 pe-3">
        <span aria-hidden="true" className="i-ri-search-line size-5 shrink-0 text-text-tertiary" />
        <Autocomplete.Input
          ref={inputRef}
          aria-label="Search documentation"
          placeholder="Search components, guides and props"
          autoComplete="off"
          spellCheck={false}
          enterKeyHint="go"
          className="h-full min-w-0 flex-1 bg-transparent text-base text-text-primary caret-primary-600 outline-hidden placeholder:text-text-placeholder"
          onKeyDown={(event) => {
            const item = highlightedRef.current
            if (event.key !== 'Enter' || isComposing(event)) return
            event.preventDefault()
            event.preventBaseUIHandler()
            if (!item || !groups.some((group) => group.items.includes(item))) return
            if (event.metaKey || event.ctrlKey) window.open(item.url, '_blank', 'noopener')
            else onNavigate(item.url)
          }}
        />
        {query !== '' && (
          <Autocomplete.Clear
            aria-label="Clear search"
            className={`flex size-6 shrink-0 items-center justify-center rounded-md text-text-quaternary hover:bg-state-base-hover hover:text-text-tertiary active:bg-state-base-active ${insetFocusRingClassName}`}
          >
            <span aria-hidden="true" className="i-ri-close-circle-fill size-4" />
          </Autocomplete.Clear>
        )}
        <DialogClose
          className={`flex h-6 shrink-0 items-center rounded-md px-1 text-text-tertiary hover:bg-state-base-hover hover:text-text-secondary active:bg-state-base-active max-sm:h-8 max-sm:px-2 max-sm:system-md-medium max-sm:text-text-accent ${insetFocusRingClassName}`}
        >
          <span className="max-sm:hidden">
            <Kbd className="h-5 px-1.5">Esc</Kbd>
            <span className="sr-only"> Close search</span>
          </span>
          <span className="sm:hidden">Cancel</span>
        </DialogClose>
      </div>
      <div className="flex min-h-0 flex-1 flex-col overflow-y-auto overscroll-contain">
        <Autocomplete.Status className="sr-only">{status}</Autocomplete.Status>
        {isLoadingSlow && (
          <StateMessage
            icon="i-ri-loader-4-line motion-safe:animate-spin"
            title="Loading search…"
          />
        )}
        {isError && (
          <StateMessage icon="i-ri-error-warning-line" title="Search is unavailable">
            <p className="system-xs-regular text-text-tertiary">
              The search index didn&rsquo;t load.{' '}
              <button type="button" onClick={retry} className={textLinkClassName}>
                Try again
              </button>
            </p>
          </StateMessage>
        )}
        {noResults && (
          <StateMessage icon="i-ri-search-eye-line" title={`No results for “${trimmed}”`}>
            <p className="system-xs-regular text-text-tertiary">
              Try a component name, a guide topic or a prop such as nativeButton.
            </p>
          </StateMessage>
        )}
        <Autocomplete.List className="px-2 pb-2 outline-hidden empty:hidden">
          {(group: SearchResultGroup) => (
            <Autocomplete.Group key={group.id} items={group.items} className="pt-2">
              <Autocomplete.GroupLabel className="flex min-w-0 items-baseline gap-1.5 px-2 pt-1 pb-1.5 system-xs-medium text-text-tertiary">
                <span className="truncate">{group.label}</span>
                {group.meta !== '' && (
                  <span className="shrink-0 text-text-quaternary">{group.meta}</span>
                )}
              </Autocomplete.GroupLabel>
              <Autocomplete.Collection>
                {(item: SearchResult) => (
                  <SearchResultItem
                    key={item.id}
                    item={item}
                    query={trimmed}
                    onNavigate={onNavigate}
                  />
                )}
              </Autocomplete.Collection>
            </Autocomplete.Group>
          )}
        </Autocomplete.List>
      </div>
      <div
        aria-hidden="true"
        className="flex h-10 shrink-0 items-center gap-4 border-t border-divider-subtle bg-background-default-subtle px-4 system-xs-regular text-text-tertiary max-sm:hidden"
      >
        <span className="inline-flex items-center gap-1.5">
          <KbdGroup>
            <Kbd>
              <span className="i-ri-arrow-up-line size-3" />
            </Kbd>
            <Kbd>
              <span className="i-ri-arrow-down-line size-3" />
            </Kbd>
          </KbdGroup>
          Navigate
        </span>
        <span className="inline-flex items-center gap-1.5">
          <Kbd>
            <span className="i-ri-corner-down-left-line size-3" />
          </Kbd>
          Open
        </span>
        <span className="inline-flex items-center gap-1.5">
          <KbdGroup>
            <PlatformModifier />
            <Kbd>
              <span className="i-ri-corner-down-left-line size-3" />
            </Kbd>
          </KbdGroup>
          Open in new tab
        </span>
      </div>
    </Autocomplete.Root>
  )
}

export { SearchPanel }
