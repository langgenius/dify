import type { SearchResult, SearchResultGroup } from '../../search/types'
import {
  Autocomplete,
  AutocompleteClear,
  AutocompleteCollection,
  AutocompleteGroup,
  AutocompleteGroupLabel,
  AutocompleteInput,
  AutocompleteInputGroup,
  AutocompleteList,
  AutocompleteStatus,
} from '@langgenius/dify-ui/autocomplete'
import { cn } from '@langgenius/dify-ui/cn'
import { DrawerContent } from '@langgenius/dify-ui/drawer'
import {
  ScrollArea,
  ScrollAreaContent,
  ScrollAreaScrollbar,
  ScrollAreaThumb,
  ScrollAreaViewport,
} from '@langgenius/dify-ui/scroll-area'
import { useLocation } from '@tanstack/react-router'
import * as React from 'react'
import { prefetchSearchIndex, useStaticDocsSearch } from '../../search/client'
import { githubTree, npmPackage, packageVersion } from '../../site/links'
import { focusRingClassName } from '../focus'
import { textLinkClassName } from '../link'
import { isComposing } from '../search'
import { revealCurrent } from '../side-nav'
import { toggleTheme } from '../theme-toggle'
import { SearchResultItem } from './result'
import { StateMessage } from './state-message'

type MobileNavPanelProps = {
  renderNavigation: (
    onNavigate: (event: React.MouseEvent<HTMLAnchorElement>) => void,
  ) => React.ReactNode
  onNavLinkClick: (event: React.MouseEvent<HTMLAnchorElement>) => void
  onSearchNavigate: (url: string) => void
  onExpand: () => void
  onClose: () => void
}

function MobileNavPanel({
  renderNavigation,
  onNavLinkClick,
  onSearchNavigate,
  onExpand,
  onClose,
}: MobileNavPanelProps) {
  const highlightedRef = React.useRef<SearchResult | undefined>(undefined)
  const scrollViewportRef = React.useRef<HTMLDivElement>(null)
  const inputRef = React.useRef<HTMLInputElement>(null)
  const pathname = useLocation({ select: (location) => location.pathname })

  const {
    query,
    setQuery,
    hasQuery,
    results,
    resultsQuery,
    noResults,
    isLoadingSlow,
    isError,
    status,
    retry,
  } = useStaticDocsSearch()
  const groups = results ?? []

  React.useEffect(() => {
    const selector = `a[href="${CSS.escape(pathname)}"]`
    // Wait one frame for the snap-point offset padding to settle before measuring
    // viewport.clientHeight; on mount the sheet starts off-screen so there is no flash.
    const frame = requestAnimationFrame(() => {
      revealCurrent(scrollViewportRef.current, selector)
    })
    return () => cancelAnimationFrame(frame)
  }, [pathname])

  const handleQueryChange = (nextValue: string) => {
    setQuery(nextValue)
    if (nextValue.trim() !== '') onExpand()
    scrollViewportRef.current?.scrollTo({ top: 0, left: 0 })
  }

  return (
    <Autocomplete
      items={groups}
      inline
      open={hasQuery}
      autoHighlight={hasQuery ? 'always' : false}
      keepHighlight={hasQuery}
      filter={null}
      value={query}
      onValueChange={handleQueryChange}
      itemToStringValue={(item: SearchResult) => item.title}
      onItemHighlighted={(item: SearchResult | undefined) => {
        highlightedRef.current = item
      }}
      onOpenChange={(open, details) => {
        if (!open && details.reason === 'escape-key') onClose()
      }}
    >
      <div
        data-mobile-nav-header=""
        className="shrink-0 cursor-grab touch-none border-b border-divider-subtle px-4 pt-2.5 pb-3 select-none active:cursor-grabbing [@media(max-height:27rem)]:pt-2 [@media(max-height:27rem)]:pb-2"
      >
        <div
          aria-hidden="true"
          className="mx-auto mb-2.5 h-1 w-10 shrink-0 rounded-full bg-state-base-handle [@media(max-height:27rem)]:mb-1.5"
        />
        <AutocompleteInputGroup className="h-11 gap-2.5 rounded-xl border-0 ps-3.5 pe-1.5 transition-[background-color] duration-150 ease-out hover:bg-components-input-bg-normal [@media(max-height:27rem)]:h-10">
          <span
            aria-hidden="true"
            className="i-ri-search-line size-4.5 shrink-0 text-text-tertiary"
          />
          <AutocompleteInput
            ref={inputRef}
            aria-label="Search documentation"
            aria-expanded={hasQuery}
            placeholder="Search docs"
            autoCapitalize="none"
            autoCorrect="off"
            spellCheck={false}
            enterKeyHint="search"
            onPointerDown={prefetchSearchIndex}
            onFocus={() => {
              prefetchSearchIndex()
              onExpand()
            }}
            className="h-full p-0 text-base select-text"
            onKeyDown={(event) => {
              if (event.key === 'Escape' && isComposing(event)) {
                event.stopPropagation()
                return
              }
              const item = highlightedRef.current
              if (event.key !== 'Enter' || isComposing(event)) return
              event.preventDefault()
              event.preventBaseUIHandler()
              if (!item || !groups.some((group) => group.items.includes(item))) return
              if (event.metaKey || event.ctrlKey) window.open(item.url, '_blank', 'noopener')
              else onSearchNavigate(item.url)
            }}
          />
          {query !== '' && (
            <AutocompleteClear
              aria-label="Clear search"
              className={cn(
                'relative size-8 rounded-lg text-text-quaternary transition-[transform,background-color,color] duration-100 ease-out [-webkit-tap-highlight-color:transparent] after:absolute after:-inset-1.5 active:scale-95 active:bg-state-base-active motion-reduce:transition-none motion-reduce:active:scale-100',
                'hover:text-text-tertiary focus-visible:bg-transparent focus-visible:text-text-quaternary',
              )}
            >
              <span aria-hidden="true" className="i-ri-close-circle-fill size-4.5" />
            </AutocompleteClear>
          )}
        </AutocompleteInputGroup>
      </div>

      <DrawerContent data-mobile-nav="" className="touch-auto overflow-hidden">
        <ScrollArea className="h-full min-h-0 flex-1">
          <ScrollAreaViewport
            ref={scrollViewportRef}
            className="docs-scroll-fade relative touch-pan-y scroll-pt-2 scroll-pb-[calc(var(--drawer-keyboard-inset,0px)+env(safe-area-inset-bottom,0px)+1.5rem)] overflow-x-hidden overflow-y-auto overscroll-y-contain"
          >
            <ScrollAreaContent
              style={{ minWidth: 0 }}
              className="pb-[calc(var(--drawer-keyboard-inset,0px)+env(safe-area-inset-bottom,0px)+1rem)]"
            >
              <AutocompleteStatus className="sr-only">{status}</AutocompleteStatus>
              {hasQuery ? (
                <div className="pt-1">
                  {isLoadingSlow && (
                    <StateMessage
                      compact
                      icon="i-ri-loader-4-line motion-safe:animate-spin"
                      title="Loading search…"
                    />
                  )}
                  {isError && (
                    <StateMessage
                      compact
                      icon="i-ri-error-warning-line"
                      title="Search is unavailable"
                    >
                      <p className="system-xs-regular text-text-tertiary">
                        The search index didn&rsquo;t load.{' '}
                        <button
                          type="button"
                          onClick={retry}
                          className={cn(
                            textLinkClassName,
                            'inline-flex min-h-11 touch-manipulation items-center',
                          )}
                        >
                          Try again
                        </button>
                      </p>
                    </StateMessage>
                  )}
                  {noResults && (
                    <StateMessage
                      compact
                      icon="i-ri-search-eye-line"
                      title={`No results for “${resultsQuery}”`}
                    >
                      <p className="system-xs-regular text-text-tertiary">
                        Try a component name, a guide topic or a prop such as nativeButton.
                      </p>
                      <button
                        type="button"
                        onClick={() => {
                          handleQueryChange('')
                          inputRef.current?.focus({ preventScroll: true })
                        }}
                        className={cn(
                          textLinkClassName,
                          'mt-1 inline-flex min-h-11 touch-manipulation items-center system-xs-medium',
                        )}
                      >
                        Clear search
                      </button>
                    </StateMessage>
                  )}
                  <AutocompleteList className="max-h-none scroll-py-0 overflow-visible px-2 pt-0 pb-2 empty:hidden">
                    {(group: SearchResultGroup) => (
                      <AutocompleteGroup
                        key={group.id}
                        items={group.items}
                        className="pt-2 first:pt-1"
                      >
                        <AutocompleteGroupLabel className="flex min-w-0 items-baseline gap-1.5 px-3 pb-1.5 normal-case">
                          <span className="truncate">{group.label}</span>
                          {group.meta !== '' && (
                            <span className="shrink-0 text-text-quaternary">{group.meta}</span>
                          )}
                        </AutocompleteGroupLabel>
                        <AutocompleteCollection>
                          {(item: SearchResult) => (
                            <SearchResultItem
                              key={item.id}
                              item={item}
                              query={resultsQuery}
                              variant="mobile"
                              onNavigate={onSearchNavigate}
                            />
                          )}
                        </AutocompleteCollection>
                      </AutocompleteGroup>
                    )}
                  </AutocompleteList>
                </div>
              ) : (
                <nav
                  aria-label="Documentation"
                  className="px-3 pt-4 pb-2 [&_li>a]:min-h-10 [&_li>a]:touch-manipulation [&_li>a]:py-2 [&_li>a]:[-webkit-tap-highlight-color:transparent] pointer-coarse:[&_li>a]:min-h-11"
                >
                  {renderNavigation(onNavLinkClick)}
                </nav>
              )}
            </ScrollAreaContent>
          </ScrollAreaViewport>
          <ScrollAreaScrollbar
            orientation="vertical"
            className="me-1 pt-2 pb-[calc(var(--drawer-keyboard-inset,0px)+env(safe-area-inset-bottom,0px)+0.5rem)]"
          >
            <ScrollAreaThumb />
          </ScrollAreaScrollbar>
        </ScrollArea>
      </DrawerContent>

      {!hasQuery && (
        <div
          data-mobile-nav-footer=""
          className="flex shrink-0 flex-wrap items-center justify-between gap-x-1 gap-y-1 border-t border-divider-subtle bg-components-panel-bg px-2.5 py-2 pb-[max(0.5rem,env(safe-area-inset-bottom,0px))] [@media(max-height:27rem)]:py-1.5"
        >
          <div className="flex min-w-0 items-center gap-0.5">
            <a
              href={githubTree}
              className={cn(
                'docs-small inline-flex min-h-10 touch-manipulation items-center gap-1.5 rounded-lg px-2 text-text-secondary transition-[transform,background-color,color] duration-150 ease-out select-none [-webkit-tap-highlight-color:transparent] hover:bg-state-base-hover hover:text-text-primary active:scale-[0.98] active:bg-state-base-active motion-reduce:transition-none motion-reduce:active:scale-100 pointer-coarse:min-h-11',
                focusRingClassName,
              )}
            >
              <span aria-hidden="true" className="i-ri-github-fill size-4.5 shrink-0" />
              <span>
                GitHub<span className="sr-only"> repository</span>
              </span>
              <span
                aria-hidden="true"
                className="i-ri-arrow-right-up-line size-3.5 shrink-0 text-text-tertiary rtl:-scale-x-100"
              />
            </a>
            <a
              href={npmPackage}
              className={cn(
                'docs-small inline-flex min-h-10 touch-manipulation items-center gap-1.5 rounded-lg px-2 text-text-secondary transition-[transform,background-color,color] duration-150 ease-out select-none [-webkit-tap-highlight-color:transparent] hover:bg-state-base-hover hover:text-text-primary active:scale-[0.98] active:bg-state-base-active motion-reduce:transition-none motion-reduce:active:scale-100 pointer-coarse:min-h-11',
                focusRingClassName,
              )}
            >
              <span aria-hidden="true" className="i-ri-npmjs-line size-4.5 shrink-0" />
              <span className="inline-flex items-baseline gap-1.5">
                <span>npm</span>
                {packageVersion && (
                  <span className="docs-inline-code text-text-tertiary tabular-nums">
                    {packageVersion}
                  </span>
                )}
              </span>
              <span className="sr-only"> package</span>
              <span
                aria-hidden="true"
                className="i-ri-arrow-right-up-line size-3.5 shrink-0 text-text-tertiary rtl:-scale-x-100"
              />
            </a>
          </div>
          <button
            type="button"
            onClick={toggleTheme}
            className={cn(
              'docs-small inline-flex min-h-10 shrink-0 cursor-pointer touch-manipulation items-center gap-1.5 rounded-lg px-2 text-text-secondary transition-[transform,background-color,color] duration-150 ease-out select-none [-webkit-tap-highlight-color:transparent] hover:bg-state-base-hover hover:text-text-primary active:scale-[0.98] active:bg-state-base-active motion-reduce:transition-none motion-reduce:active:scale-100 pointer-coarse:min-h-11',
              focusRingClassName,
            )}
          >
            <span aria-hidden="true" className="i-ri-moon-line size-4.5 shrink-0 dark:hidden" />
            <span
              aria-hidden="true"
              className="i-ri-sun-line hidden size-4.5 shrink-0 dark:block"
            />
            <span className="dark:hidden">
              <span className="sr-only">Switch to </span>Dark theme
            </span>
            <span className="hidden dark:inline">
              <span className="sr-only">Switch to </span>Light theme
            </span>
          </button>
        </div>
      )}
    </Autocomplete>
  )
}

export { MobileNavPanel }
export type { MobileNavPanelProps }
