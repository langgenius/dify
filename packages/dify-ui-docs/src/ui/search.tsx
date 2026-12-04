import type { SearchResult, SearchResultGroup } from '../search/types'
import { Autocomplete } from '@base-ui/react/autocomplete'
import {
  createDialogHandle,
  Dialog,
  DialogBackdrop,
  DialogClose,
  DialogPopup,
  DialogPortal,
  DialogTitle,
  DialogTrigger,
  DialogViewport,
} from '@langgenius/dify-ui/dialog'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Kbd, KbdGroup } from '@langgenius/dify-ui/kbd'
import { Tooltip, TooltipContent, TooltipTrigger } from '@langgenius/dify-ui/tooltip'
import { useRouter } from '@tanstack/react-router'
import * as React from 'react'
import { prefetchSearchIndex, useStaticDocsSearch } from '../search/client'
import { findNavigationEntry } from '../site/navigation'
import { pagePath } from '../site/paths'
import { insetFocusRingClassName } from './focus'
import { textLinkClassName } from './link'
import { SearchResultItem } from './search/result'
import { StateMessage } from './search/state-message'

const searchHandle = createDialogHandle()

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

function useDocsSearch(query: string) {
  return useStaticDocsSearch(query)
}

function isEditableTarget(target: EventTarget | null) {
  return (
    target instanceof HTMLElement &&
    (target.isContentEditable ||
      target.closest('input, textarea, select, [contenteditable]') !== null)
  )
}

function useSearchShortcut() {
  React.useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.defaultPrevented || event.isComposing) return
      const modifierK =
        event.key.toLowerCase() === 'k' && (event.metaKey || event.ctrlKey) && !event.altKey
      if (modifierK) {
        event.preventDefault()
        if (searchHandle.isOpen) searchHandle.close()
        else searchHandle.open(null)
        return
      }
      const slash =
        event.key === '/' &&
        !event.metaKey &&
        !event.ctrlKey &&
        !event.altKey &&
        !isEditableTarget(event.target)
      if (!slash || searchHandle.isOpen) return
      event.preventDefault()
      searchHandle.open(null)
    }
    document.addEventListener('keydown', onKeyDown)
    return () => document.removeEventListener('keydown', onKeyDown)
  }, [])
}

function isComposing(event: React.KeyboardEvent) {
  // oxlint-disable-next-line typescript/no-deprecated -- Safari reports IME Enter only through keyCode 229.
  return event.nativeEvent.isComposing || event.keyCode === 229
}

function PlatformModifier() {
  return (
    <React.Fragment>
      <Kbd className="hidden in-data-[platform=mac]:inline-flex">⌘</Kbd>
      <Kbd className="in-data-[platform=mac]:hidden">Ctrl</Kbd>
    </React.Fragment>
  )
}

type SearchPanelProps = {
  inputRef: React.RefObject<HTMLInputElement | null>
  onNavigate: (url: string) => void
}

function SearchPanel({ inputRef, onNavigate }: SearchPanelProps) {
  const [query, setQuery] = React.useState('')
  const highlightedRef = React.useRef<SearchResult | undefined>(undefined)
  const { trimmed, results, noResults, isLoadingSlow, isError, status, retry } =
    useDocsSearch(query)
  let groups: SearchResultGroup[] = []
  if (trimmed === '' || noResults) groups = suggestedGroups
  else if (results) groups = results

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
        if (!open && details.reason === 'escape-key') searchHandle.close()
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
            if (event.key !== 'Enter' || isComposing(event) || !item) return
            event.preventDefault()
            event.preventBaseUIHandler()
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

function focusHashTarget(hash: string) {
  const target = document.getElementById(decodeURIComponent(hash))
  if (!target) return
  if (!target.matches('a[href], button, input, select, textarea, [tabindex]'))
    target.setAttribute('tabindex', '-1')
  target.focus({ preventScroll: true })
}

function SearchDialog() {
  const router = useRouter()
  const inputRef = React.useRef<HTMLInputElement>(null)
  const navigatedRef = React.useRef(false)
  useSearchShortcut()

  const navigate = (url: string) => {
    navigatedRef.current = true
    searchHandle.close()
    const [pathname, hash] = url.split('#')
    const samePage = pathname === router.state.location.pathname
    void router.navigate({ href: url }).then(() => {
      if (samePage && hash) requestAnimationFrame(() => focusHashTarget(hash))
    })
  }

  return (
    <Dialog
      handle={searchHandle}
      onOpenChange={(open) => {
        if (open) navigatedRef.current = false
      }}
    >
      <DialogPortal>
        <DialogBackdrop />
        <DialogViewport className="flex items-start justify-center sm:px-4 sm:pt-[12dvh]">
          <DialogPopup
            initialFocus={inputRef}
            finalFocus={() => !navigatedRef.current}
            className="flex h-dvh w-full flex-col overflow-hidden bg-components-panel-bg outline-hidden transition-none sm:h-auto sm:max-h-[min(36rem,80dvh)] sm:max-w-160 sm:rounded-2xl sm:border-[0.5px] sm:border-components-panel-border sm:shadow-2xl"
          >
            <DialogTitle className="sr-only">Search documentation</DialogTitle>
            <SearchPanel inputRef={inputRef} onNavigate={navigate} />
          </DialogPopup>
        </DialogViewport>
      </DialogPortal>
    </Dialog>
  )
}

function SearchTrigger({ variant }: { variant: 'field' | 'icon' }) {
  if (variant === 'icon') {
    return (
      <Tooltip>
        <TooltipTrigger
          render={
            <DialogTrigger
              handle={searchHandle}
              onPointerEnter={prefetchSearchIndex}
              onFocus={prefetchSearchIndex}
              render={
                <IconButton size="lg" aria-label="Search docs">
                  <span aria-hidden="true" className="i-ri-search-line size-5" />
                </IconButton>
              }
            />
          }
        />
        <TooltipContent>Search</TooltipContent>
      </Tooltip>
    )
  }
  return (
    <DialogTrigger
      handle={searchHandle}
      onPointerEnter={prefetchSearchIndex}
      onFocus={prefetchSearchIndex}
      aria-keyshortcuts="Meta+K Control+K /"
      className="flex h-8 w-64 items-center gap-2 rounded-lg border-[0.5px] border-transparent bg-components-input-bg-normal ps-2 pe-1.5 system-sm-regular text-components-input-text-placeholder hover:bg-components-input-bg-hover data-popup-open:border-components-input-border-active data-popup-open:bg-components-input-bg-active data-popup-open:shadow-xs"
    >
      <span aria-hidden="true" className="i-ri-search-line size-4 shrink-0" />
      Search docs
      <KbdGroup aria-hidden="true" className="ms-auto">
        <PlatformModifier />
        <Kbd>K</Kbd>
      </KbdGroup>
    </DialogTrigger>
  )
}

export {
  focusHashTarget,
  isComposing,
  prefetchSearchIndex,
  SearchDialog,
  searchHandle,
  SearchTrigger,
  useDocsSearch,
}
